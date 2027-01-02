"""Shopping flows: saved addresses, orders, delivery tracking, and reorder."""

import secrets
import time

from app.cart_actions import (
    check_and_merge_adds,
    expected_cart_changes,
    format_unconfirmed_change,
    verify_cart_changes,
)
from app.conversation import MAX_QUANTITY
from app.instamart_client import SwiggyRateLimitError
from app.instamart_results import (
    address_choices,
    extract_orders,
    extract_reorder_items,
    format_delivery_status,
    format_orders,
    order_id,
    select_address,
)
from app.shopping_session import (
    READ_ERRORS_WITH_RUNTIME,
    ChoiceExpired,
    ReconnectRequired,
    rate_limit_message,
)

_READ_ERRORS = READ_ERRORS_WITH_RUNTIME
_REORDER_LIMIT = 3
_UNCERTAIN_REORDER = 'Could not confirm that reorder with Swiggy. Please check your cart before trying again.'
_REREAD_REORDER = (
    'Sent the reorder to Swiggy, but could not re-read your cart to confirm it. '
    'Please check your cart before trying again.'
)


def _raw_address_map(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    addresses = data.get('addresses') if isinstance(data, dict) else None
    if not isinstance(addresses, list):
        return {}
    return {
        entry['id']: entry
        for entry in addresses
        if isinstance(entry, dict) and isinstance(entry.get('id'), str)
    }


class MoreActionsMixin:
    def _resolve_address(self, addresses_envelope):
        choices = address_choices(addresses_envelope)
        valid_ids = {choice[0] for choice in choices}
        with self._lock:
            active_id = self._active_address_id
            if active_id is not None:
                if active_id in valid_ids:
                    return active_id
                self._active_address_id = None
        return select_address(addresses_envelope)

    def list_addresses(self):
        try:
            snapshot, addresses = self._get_addresses(with_snapshot=True, force=True)
            choices = address_choices(addresses)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not load your saved addresses right now. Please try again.', None

        if not choices:
            return 'No saved delivery addresses found. Add one in the Swiggy app first.', None

        raw_by_id = _raw_address_map(addresses)
        with self._lock:
            active_id = self._active_address_id

        lines = ['Choose delivery address:\n(Doesn\'t change your Swiggy default.)']
        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for idx, (address_id, label) in enumerate(choices, start=1):
            key = 'sa_' + secrets.token_urlsafe(16)
            tag_entry = raw_by_id.get(address_id)
            tag = (
                tag_entry.get('addressTag') or tag_entry.get('addressCategory')
                if isinstance(tag_entry, dict) else None
            )
            tag_text = tag.strip() if isinstance(tag, str) and tag.strip() else None
            prefix = f'{tag_text}: ' if tag_text else ''
            mark = ' (active)' if address_id == active_id else ''
            lines.append(f'{idx}. {prefix}{label}{mark}')
            short_base = tag_text if tag_text else label.split(',')[0].strip()
            button_label = f'{idx}. {short_base}'[:24]
            if address_id == active_id:
                button_label = f'✓ {button_label}'[:26]
            entries[key] = ('select_address', expiry, address_id, label[:80], snapshot)
            buttons.append([{'text': button_label, 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare address options right now. Please try again.', None

        return '\n'.join(lines), {'inline_keyboard': buttons}

    def _select_active_address(self, address_id, label, snapshot):
        try:
            addresses = self._get_addresses(expected_snapshot=snapshot)
            valid_ids = {choice[0] for choice in address_choices(addresses)}
        except ChoiceExpired:
            return 'That choice expired. Please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except _READ_ERRORS:
            return 'Could not verify that address right now. Please try again.'
        if address_id not in valid_ids:
            return 'That address is no longer saved in Swiggy. Please send "addresses" to refresh.'
        with self._lock:
            self._active_address_id = address_id
            self._address_cache = None
        return (
            f'Using address: {label}.\n'
            'Switch anytime — resets after a restart or idle sleep.'
        )

    def order_history(self):
        try:
            result = self._call('get_orders', {'count': 3})
            return format_orders(result, limit=3)
        except ChoiceExpired:
            return 'Connection changed. Please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except _READ_ERRORS:
            return 'Could not load your order history right now. Please try again.'

    def track_active_order(self):
        try:
            snapshot, active_env = self._call('get_orders', {'activeOnly': True, 'count': 5}, with_snapshot=True)
            active_orders = extract_orders(active_env)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not check active deliveries right now. Please try again.', None

        if not active_orders:
            try:
                recent_env = self._call('get_orders', {'count': 1}, expected_snapshot=snapshot)
                recent_orders = extract_orders(recent_env)
            except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, *_READ_ERRORS):
                return 'You have no active Swiggy Instamart delivery right now.', None
            if not recent_orders:
                return 'You have no active Swiggy Instamart delivery right now.', None
            latest_lines = format_orders(recent_env, limit=1).split('\n', 1)
            latest_body = latest_lines[1] if len(latest_lines) > 1 else latest_lines[0]
            return f'No active delivery right now.\n\nLatest order:\n{latest_body}', None

        usable = [(order_id(entry), entry) for entry in active_orders]
        usable = [(oid, entry) for oid, entry in usable if oid]
        if not usable:
            return 'Swiggy returned an active order without an order reference. Please check the Swiggy app.', None

        try:
            addresses = self._get_addresses(expected_snapshot=snapshot)
            choices = address_choices(addresses)
            addr_id = self._resolve_address(addresses) or (choices[0][0] if choices else None)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not verify your delivery address to track this order. Please try again.', None

        if not addr_id:
            return 'Add a delivery address in Swiggy first.', None

        if len(usable) == 1:
            return self._fetch_delivery_status(usable[0][0], addr_id, snapshot), None

        lines = ['Which active order should I track?']
        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for idx, (oid, entry) in enumerate(usable[:3], start=1):
            key = 'to_' + secrets.token_urlsafe(16)
            entries[key] = ('track_order', expiry, oid, addr_id, snapshot)
            raw_status = entry.get('orderStatus') or entry.get('status') or entry.get('deliveryStatus')
            status_text = raw_status.strip()[:40] if isinstance(raw_status, str) and raw_status.strip() else 'Active order'
            lines.append(f'{idx}. {status_text}')
            buttons.append([{'text': f'{idx}. {status_text[:20]}', 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare order options right now. Please try again.', None
        return '\n'.join(lines), {'inline_keyboard': buttons}

    def _fetch_delivery_status(self, target_order_id, addr_id, snapshot):
        try:
            result = self._call(
                'get_delivery_status',
                {'orderId': target_order_id, 'addressId': addr_id},
                expected_snapshot=snapshot,
            )
            return format_delivery_status(result)
        except ChoiceExpired:
            return 'That choice expired. Please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except _READ_ERRORS:
            return 'Could not load delivery status right now. Please check the Swiggy app.'

    def reorder_preview(self):
        try:
            snapshot, orders_env = self._call('get_orders', {'count': 1}, with_snapshot=True)
            orders = extract_orders(orders_env)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not load your last order right now. Nothing was added.', None

        if not orders:
            return 'You have no past Swiggy Instamart order to reorder.', None

        items, extra_count = extract_reorder_items(orders[0], limit=_REORDER_LIMIT)
        if not items:
            return 'Your last order did not include readable item names to preview. Nothing was added.', None

        try:
            addresses = self._get_addresses(expected_snapshot=snapshot)
            choices = address_choices(addresses)
            addr_id = self._resolve_address(addresses)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not check your delivery address right now. Nothing was added.', None

        if not choices:
            return 'Add a delivery address in Swiggy first.', None
        if not addr_id:
            return 'Please choose an address first (say "show my addresses") before previewing a reorder.', None

        clamped_items = []
        clamped_lines = []
        for query, raw_qty in items:
            capped = min(raw_qty, MAX_QUANTITY)
            if raw_qty > MAX_QUANTITY:
                clamped_lines.append(f'- Quantity for "{query}" capped from {raw_qty} to {MAX_QUANTITY}.')
            clamped_items.append((query, capped))
        try:
            search_outcomes = self._parallel_search_products(
                clamped_items, addr_id, snapshot, limit=3, read_errors=_READ_ERRORS,
            )
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None

        ready = []
        skipped_lines = []
        ready_lines = []
        for query, qty, candidates, exc in search_outcomes:
            if exc is not None:
                if isinstance(exc, _READ_ERRORS):
                    skipped_lines.append(f'- Could not check "{query}".')
                    continue
                raise exc
            if not candidates:
                skipped_lines.append(f'- Unavailable: "{query}".')
                continue
            if len(candidates) > 1:
                skipped_lines.append(f'- Multiple matches for "{query}" (skipped so I do not guess).')
                continue
            cand = candidates[0]
            ready.append((query, cand, qty))
            ready_lines.append(f'- {cand.name} ({cand.pack}) × {qty} — ₹{cand.price:g}')

        lines = ['Reorder preview (nothing added yet):']
        if ready_lines:
            lines.append('Available to add:')
            lines.extend(ready_lines)
        if clamped_lines:
            lines.append('Quantity capped:')
            lines.extend(clamped_lines)
        if skipped_lines:
            lines.append('Skipped:')
            lines.extend(skipped_lines)
        if extra_count > 0:
            word = 'item' if extra_count == 1 else 'items'
            lines.append(f'Note: Your last order had {extra_count} more {word} not included in this preview.')

        if not ready:
            return '\n'.join(lines), None

        key = 'ro_' + secrets.token_urlsafe(16)
        expiry = time.monotonic() + 600
        try:
            self._store_cart_choices({key: ('reorder_confirm', expiry, tuple(ready), addr_id, snapshot)})
        except (OSError, RuntimeError):
            return 'Could not prepare confirmation button right now. Nothing was added.', None
        return (
            '\n'.join(lines),
            {'inline_keyboard': [[{'text': 'Add available items', 'callback_data': key}]]},
        )

    def _apply_reorder(self, ready_items, addr_id, snapshot):
        _, _, existing, err = self._read_cart_items(unchanged='Nothing was added', snapshot=snapshot)
        if err is not None:
            return err

        search_queries = [(query, qty) for query, _cand, qty in ready_items]
        try:
            search_outcomes = self._parallel_search_products(
                search_queries, addr_id, snapshot, limit=3, read_errors=_READ_ERRORS,
            )
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)

        drift_lines = []
        summed = {}
        for (_query, preview_cand, qty), (search_query, _sqty, live_candidates, exc) in zip(
            ready_items, search_outcomes, strict=True,
        ):
            if exc is not None:
                if isinstance(exc, _READ_ERRORS):
                    drift_lines.append(f'- Could not re-check "{search_query}" right now.')
                    continue
                raise exc
            live_cand = next((c for c in live_candidates if c.spin_id == preview_cand.spin_id), None)
            if live_cand is None:
                drift_lines.append(f'- "{preview_cand.name}" ({preview_cand.pack}) is out of stock or unavailable now.')
                continue
            if live_cand.price != preview_cand.price:
                drift_lines.append(
                    f'- "{preview_cand.name}" ({preview_cand.pack}) price changed '
                    f'from ₹{preview_cand.price:g} to ₹{live_cand.price:g}.'
                )
                continue
            if live_cand.spin_id in summed:
                prev_cand, prev_qty = summed[live_cand.spin_id]
                summed[live_cand.spin_id] = (prev_cand, prev_qty + qty)
            else:
                summed[live_cand.spin_id] = (live_cand, qty)

        if drift_lines:
            return (
                'Items changed since your preview. Nothing was added:\n'
                + '\n'.join(drift_lines)
                + '\nPlease preview reorder again to review.'
            )

        _, checked, payload_items, added_lines, skipped_lines, has_changes = check_and_merge_adds(existing, summed)
        if not has_changes:
            return '\n'.join(skipped_lines) if skipped_lines else 'Nothing was added to your cart.'

        args = {'items': payload_items}
        if isinstance(addr_id, str) and addr_id:
            args['selectedAddressId'] = addr_id
        summary_lines = added_lines + skipped_lines
        expected_changes = expected_cart_changes(existing, add_checked=checked)
        after_holder = [None]

        def format_reorder(cart_text):
            mismatches = verify_cart_changes(after_holder[0], expected_changes)
            if mismatches:
                return format_unconfirmed_change(mismatches, cart_text, extra_lines=skipped_lines)
            return '\n'.join(summary_lines) + '\n\n' + cart_text

        return self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain=_UNCERTAIN_REORDER,
            reread_failed=_REREAD_REORDER,
            format_cart_reply=format_reorder,
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
