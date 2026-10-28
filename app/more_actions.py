"""Read-only shopping flows: saved addresses and in-memory Active Address."""

import secrets
import time
from urllib.error import URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.conversation import MAX_QUANTITY
from app.instamart_client import SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    cart_item_arg,
    extract_orders,
    extract_reorder_items,
    format_delivery_status,
    format_orders,
    order_id,
    product_candidates,
    select_address,
)
from app.shopping_session import ChoiceExpired, ReconnectRequired, rate_limit_message

_READ_ERRORS = (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError)
_REORDER_LIMIT = 3
_UNCERTAIN_REORDER = 'I could not confirm that reorder with Swiggy. Please check your cart before trying again.'
_REREAD_REORDER = (
    'I sent the reorder to Swiggy, but could not re-read your cart to confirm it. '
    'Please check your cart before trying again.'
)


def _format_address_button(address_entry, fallback_label):
    if isinstance(address_entry, dict):
        tag = address_entry.get('addressTag') or address_entry.get('addressCategory')
        if isinstance(tag, str) and tag.strip():
            combined = f'{tag.strip()}: {fallback_label}'
            return combined[:60]
    return fallback_label[:60]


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
    def clear_active_address(self):
        with self._lock:
            self._active_address_id = None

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
            snapshot, addresses = self._call('get_addresses', {}, with_snapshot=True)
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

        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for address_id, label in choices:
            key = 'sa_' + secrets.token_urlsafe(16)
            button_label = _format_address_button(raw_by_id.get(address_id), label)
            if address_id == active_id:
                button_label = f'✓ {button_label}'[:60]
            entries[key] = ('select_address', expiry, address_id, label[:80], snapshot)
            buttons.append([{'text': button_label, 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare address options right now. Please try again.', None

        return (
            (
                'Choose an active delivery address for this chat '
                '(your Swiggy default and cart will not be changed):'
            ),
            {'inline_keyboard': buttons},
        )

    def _select_active_address(self, address_id, label, snapshot):
        try:
            current = self._store.snapshot(self._store.allowed_user_id)
        except (psycopg.Error, ValueError):
            return 'Could not verify your connection. Please try again.'
        if current is None:
            return 'Please sign in to Swiggy again.'
        if current != snapshot:
            return 'That choice expired. Please try again.'
        with self._lock:
            self._active_address_id = address_id
        return (
            f'Active delivery address set to: {label}.\n'
            'I will use this for searches and cart adds in this chat until you switch, '
            'disconnect, or the server restarts. Your Swiggy default and cart were not changed.'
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
            latest = format_orders(recent_env, limit=1)
            return f'You have no active Swiggy Instamart delivery right now.\n\nLatest order:\n{latest}', None

        usable = [(order_id(entry), entry) for entry in active_orders]
        usable = [(oid, entry) for oid, entry in usable if oid]
        if not usable:
            return 'Swiggy returned an active order without an order reference. Please check the Swiggy app.', None

        try:
            addresses = self._call('get_addresses', {}, expected_snapshot=snapshot)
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

        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for idx, (oid, entry) in enumerate(usable[:3], start=1):
            key = 'to_' + secrets.token_urlsafe(16)
            entries[key] = ('track_order', expiry, oid, addr_id, snapshot)
            raw_status = entry.get('orderStatus') or entry.get('status') or entry.get('deliveryStatus')
            status_text = raw_status.strip()[:30] if isinstance(raw_status, str) and raw_status.strip() else 'Active order'
            buttons.append([{'text': f'Order {idx}: {status_text}'[:60], 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare order options right now. Please try again.', None
        return 'Which active order should I track?', {'inline_keyboard': buttons}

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
            addresses = self._call('get_addresses', {}, expected_snapshot=snapshot)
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

        ready = []
        skipped_lines = []
        ready_lines = []
        for query, raw_qty in items:
            qty = min(raw_qty, MAX_QUANTITY)
            try:
                result = self._call('search_products', {'query': query, 'addressId': addr_id}, expected_snapshot=snapshot)
                candidates = product_candidates(result, limit=3)
            except ChoiceExpired:
                return 'Connection changed. Please try again.', None
            except ReconnectRequired:
                return 'Please sign in to Swiggy again.', None
            except SwiggyRateLimitError as exc:
                return rate_limit_message(exc), None
            except _READ_ERRORS:
                skipped_lines.append(f'- Could not check "{query}".')
                continue
            if not candidates:
                skipped_lines.append(f'- Unavailable: "{query}".')
                continue
            if len(candidates) > 1:
                skipped_lines.append(f'- Multiple matches for "{query}" (skipped so I do not guess).')
                continue
            cand = candidates[0]
            ready.append((cand, qty))
            ready_lines.append(f'- {cand.name} ({cand.pack}) × {qty} — ₹{cand.price:g}')

        lines = ['Reorder preview (nothing added yet):']
        if ready_lines:
            lines.append('Available to add:')
            lines.extend(ready_lines)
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

        summed = {}
        for cand, qty in ready_items:
            if cand.spin_id in summed:
                prev_cand, prev_qty = summed[cand.spin_id]
                summed[cand.spin_id] = (prev_cand, prev_qty + qty)
            else:
                summed[cand.spin_id] = (cand, qty)

        existing_by_spin = {item['spinId']: item for item in existing}
        checked = {}
        added_lines = []
        skipped_lines = []
        for spin_id, (cand, add_qty) in summed.items():
            existing_item = existing_by_spin.get(spin_id)
            existing_qty = existing_item['quantity'] if existing_item is not None else 0
            max_q = cand.max_quantity or (existing_item['maxQuantity'] if existing_item is not None else None)
            if max_q is not None and existing_qty + add_qty > max_q:
                skipped_lines.append(
                    f'- Cannot add {add_qty} of {cand.name} ({cand.pack}) — Swiggy allows at most {max_q}.'
                )
                continue
            checked[spin_id] = (cand, add_qty)
            added_lines.append(f'- Added {cand.name} ({cand.pack}) × {add_qty}.')

        if not checked:
            return '\n'.join(skipped_lines) if skipped_lines else 'Nothing was added to your cart.'

        payload_items = []
        handled = set()
        for item in existing:
            item_qty = item['quantity']
            if item['spinId'] in checked:
                item_qty += checked[item['spinId']][1]
                handled.add(item['spinId'])
            payload_items.append(cart_item_arg(item['spinId'], item_qty, item['skuId']))
        for spin_id, (cand, add_qty) in checked.items():
            if spin_id not in handled:
                payload_items.append(cart_item_arg(cand.spin_id, add_qty, cand.sku_id))

        args = {'items': payload_items}
        if isinstance(addr_id, str) and addr_id:
            args['selectedAddressId'] = addr_id
        summary_lines = added_lines + skipped_lines
        return self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain=_UNCERTAIN_REORDER,
            reread_failed=_REREAD_REORDER,
            format_cart_reply=lambda cart_text: '\n'.join(summary_lines) + '\n\n' + cart_text,
        )
