"""Cart add, remove, and clear flows with confirmation checks."""

import secrets
import time

from app.conversation import MAX_MULTI_ITEMS, MAX_QUANTITY
from app.instamart_client import SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    cart_item_arg,
    cart_write_items,
    format_cart,
    match_cart_items,
    merge_cart_add_items,
    product_candidates,
)
from app.shopping_session import (
    READ_ERRORS,
    READ_ERRORS_WITH_RUNTIME,
    ChoiceExpired,
    ReconnectRequired,
    rate_limit_message,
)

_QTY_ERROR = f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.'
CONFIRM_LARGE_QTY = 4
_CART_READ_ERRORS = READ_ERRORS
_CART_ADDR_ERRORS = READ_ERRORS_WITH_RUNTIME
_UNCERTAIN_UPDATE = 'Could not confirm that cart update with Swiggy. Please check your cart before trying again.'
_REREAD_UPDATE = (
    'Sent the update to Swiggy, but could not re-read your cart to confirm it. '
    'Please check your cart before trying again.'
)


def _valid_qty(qty):
    return type(qty) is int and 1 <= qty <= MAX_QUANTITY


def _item_label(item, *, with_qty=False):
    variant = item['itemVariant']
    base = f"{item['itemName']} ({variant})" if variant else item['itemName']
    return f"{base} × {item['quantity']}" if with_qty else base


def _short_numbered_btn(idx, name, price=None, *, max_len=24):
    clean = ' '.join(name.split())
    if price is None:
        return f'{idx}. {clean[:max_len]}'
    suffix = f' · ₹{price:g}'
    avail = max(4, max_len - len(suffix) - len(f'{idx}. '))
    return f'{idx}. {clean[:avail].rstrip()}{suffix}'


def check_and_merge_adds(existing, ready_by_spin):
    existing_qty_by_spin = {}
    existing_max_by_spin = {}
    for item in existing:
        sid = item['spinId']
        existing_qty_by_spin[sid] = existing_qty_by_spin.get(sid, 0) + item['quantity']
        item_max = item.get('maxQuantity')
        if item_max is not None:
            prev_max = existing_max_by_spin.get(sid)
            existing_max_by_spin[sid] = item_max if prev_max is None else min(prev_max, item_max)

    checked = {}
    cap_skipped = []
    for spin_id, (cand, add_qty) in ready_by_spin.items():
        existing_qty = existing_qty_by_spin.get(spin_id, 0)
        if add_qty > MAX_QUANTITY or existing_qty + add_qty > MAX_QUANTITY:
            cap_skipped.append(
                f'- Cannot add {add_qty} of {cand.name} ({cand.pack}) — '
                f'total would exceed the {MAX_QUANTITY} limit. Please reduce the quantity.'
            )
            continue
        max_q = cand.max_quantity or existing_max_by_spin.get(spin_id)
        if max_q is not None and existing_qty + add_qty > max_q:
            cap_skipped.append(
                f'- Cannot add {add_qty} of {cand.name} ({cand.pack}) — Swiggy allows at most {max_q}.'
            )
            continue
        checked[spin_id] = (cand, add_qty)

    payload_items, added_lines, limit_skipped, has_changes = merge_cart_add_items(existing, checked)
    return existing_qty_by_spin, checked, payload_items, added_lines, cap_skipped + limit_skipped, has_changes


def needs_large_qty_confirm(existing_qty_by_spin, checked_by_spin):
    total_add_qty = sum(add_qty for _cand, add_qty in checked_by_spin.values())
    if total_add_qty >= CONFIRM_LARGE_QTY:
        return True
    return any(
        existing_qty_by_spin.get(spin_id, 0) + add_qty >= CONFIRM_LARGE_QTY
        for spin_id, (_cand, add_qty) in checked_by_spin.items()
    )


def expected_cart_changes(existing, *, add_checked=None, remove_by_spin=None):
    expected = {}
    labels = {}
    for item in existing:
        sid = item['spinId']
        expected[sid] = expected.get(sid, 0) + item['quantity']
        labels.setdefault(sid, _item_label(item))
    if add_checked:
        for sid, (cand, add_qty) in add_checked.items():
            expected[sid] = expected.get(sid, 0) + add_qty
            labels.setdefault(sid, f'{cand.name} ({cand.pack})')
    if remove_by_spin:
        for sid, req_qty in remove_by_spin.items():
            cur = expected.get(sid, 0)
            if req_qty is None or req_qty >= cur:
                expected[sid] = 0
            else:
                expected[sid] = cur - req_qty
    return [(sid, labels[sid], qty) for sid, qty in expected.items()]


def verify_cart_changes(after_env, expected_changes):
    try:
        items = cart_write_items(after_env)
    except SwiggyToolError:
        return [
            f'- Unconfirmed change for {label}: could not verify quantity in cart.'
            for _sid, label, _qty in expected_changes
        ]
    actual = {}
    for item in items:
        sid = item['spinId']
        actual[sid] = actual.get(sid, 0) + item['quantity']
    mismatches = []
    for sid, label, expected_qty in expected_changes:
        seen_qty = actual.get(sid, 0)
        if seen_qty != expected_qty:
            mismatches.append(
                f'- Unconfirmed change for {label}: expected {expected_qty} in cart, saw {seen_qty}.'
            )
    return mismatches


def format_unconfirmed_change(mismatches, cart_text, *, extra_lines=None):
    lines = ['Unconfirmed change — please check your cart before trying again.']
    lines.extend(mismatches)
    if extra_lines:
        lines.extend(extra_lines)
    return '\n'.join(lines) + '\n\n' + cart_text


def _session_error(exc, unchanged):
    if isinstance(exc, ChoiceExpired):
        return f'Connection changed. {unchanged} — please try again.'
    if isinstance(exc, ReconnectRequired):
        return f'Please sign in to Swiggy again. {unchanged}.'
    if isinstance(exc, SwiggyRateLimitError):
        return rate_limit_message(exc)
    return None


class CartActionsMixin:
    def _prompt_address_for_add(self, on_selected, make_choice):
        try:
            snapshot, addresses = self._get_addresses(with_snapshot=True)
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected = self._resolve_address(addresses)
            if selected:
                return on_selected(selected, snapshot)
            entries = {}
            buttons = []
            expiry = time.monotonic() + 600
            for address_id, label in choices:
                key = 'ca_' + secrets.token_urlsafe(16)
                entries[key] = make_choice(expiry, address_id, snapshot)
                buttons.append([{'text': label[:60], 'callback_data': key}])
            try:
                self._store_cart_choices(entries)
            except (OSError, RuntimeError):
                return 'Could not prepare address options right now. Nothing was added.', None
            return 'Choose a delivery address:', {'inline_keyboard': buttons}
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError) as exc:
            return _session_error(exc, 'Nothing was added'), None
        except _CART_ADDR_ERRORS:
            return 'Could not check your addresses right now. Nothing was added.', None

    def _read_cart_items(self, *, unchanged, snapshot=None):
        try:
            if snapshot is None:
                snap, cart_env = self._call('get_cart', {}, with_snapshot=True)
            else:
                snap = snapshot
                cart_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            return snap, cart_env, cart_write_items(cart_env), None
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError) as exc:
            return None, None, None, _session_error(exc, unchanged)
        except _CART_READ_ERRORS:
            verb = 'adding' if 'added' in unchanged else 'removing'
            return None, None, None, f'Could not read your cart safely before {verb}. Nothing was changed.'

    def add(self, query, qty=1):
        if not _valid_qty(qty):
            return _QTY_ERROR, None
        return self._prompt_address_for_add(
            lambda address_id, snapshot: self._resolve_and_add(query, qty, address_id, snapshot),
            lambda expiry, address_id, snapshot: ('add_address', expiry, query, qty, address_id, snapshot),
        )

    def add_many(self, items):
        if not items or len(items) > MAX_MULTI_ITEMS:
            return f'Please send up to {MAX_MULTI_ITEMS} items at a time.', None
        normalized = []
        for query, raw_qty in items:
            qty = 1 if raw_qty is None else raw_qty
            if not _valid_qty(qty):
                return _QTY_ERROR, None
            normalized.append((query, qty))
        return self._prompt_address_for_add(
            lambda address_id, snapshot: self._resolve_and_add_many(normalized, address_id, snapshot),
            lambda expiry, address_id, snapshot: ('add_many_address', expiry, tuple(normalized), address_id, snapshot),
        )

    def _resolve_and_add_many(self, normalized_items, address_id, snapshot):
        _, cart_env, existing, err = self._read_cart_items(unchanged='Nothing was added', snapshot=snapshot)
        if err is not None:
            return err, None

        try:
            search_outcomes = self._parallel_search_products(
                normalized_items, address_id, snapshot, limit=3, read_errors=_CART_READ_ERRORS,
            )
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError) as exc:
            return _session_error(exc, 'Nothing was added'), None

        ready_by_spin = {}
        ambiguous = []
        skipped_lines = []
        for query, qty, candidates, exc in search_outcomes:
            if exc is not None:
                if isinstance(exc, _CART_READ_ERRORS):
                    skipped_lines.append(f'- Could not search for "{query}".')
                    continue
                raise exc
            if not candidates:
                skipped_lines.append(f'- No available match for "{query}".')
                continue
            if len(candidates) == 1:
                cand = candidates[0]
                if cand.spin_id in ready_by_spin:
                    prev_cand, prev_qty = ready_by_spin[cand.spin_id]
                    ready_by_spin[cand.spin_id] = (prev_cand, prev_qty + qty)
                else:
                    ready_by_spin[cand.spin_id] = (cand, qty)
                continue
            ambiguous.append((query, qty, candidates))

        existing_qty_by_spin, checked, payload_items, added_lines, limit_skipped, has_changes = check_and_merge_adds(
            existing, ready_by_spin,
        )
        skipped_lines.extend(limit_skipped)
        summary_lines = added_lines + skipped_lines
        for query, _qty, _candidates in ambiguous:
            summary_lines.append(f'- Please pick which "{query}" to add below.')

        if has_changes and needs_large_qty_confirm(existing_qty_by_spin, checked):
            key = 'ca_' + secrets.token_urlsafe(16)
            cancel_key = 'cx_' + secrets.token_urlsafe(16)
            expiry = time.monotonic() + 600
            checked_items = tuple((cand, qty) for cand, qty in checked.values())
            try:
                self._store_cart_choices({
                    key: ('add_many_confirmed', expiry, checked_items, address_id, snapshot),
                    cancel_key: ('cancel', expiry, 'Cancelled. Nothing was added.'),
                })
            except (OSError, RuntimeError):
                return 'Could not prepare confirmation right now. Nothing was added.', None
            total_qty = sum(qty for _cand, qty in checked_items)
            prompt_lines = [f'Add {total_qty} items to your cart?']
            for cand, qty in checked_items:
                prev_qty = existing_qty_by_spin.get(cand.spin_id, 0)
                note = f' (total {prev_qty + qty} in cart)' if prev_qty else ''
                prompt_lines.append(f'- {cand.name} ({cand.pack}) × {qty}{note}')
            if skipped_lines:
                prompt_lines.extend(skipped_lines)
            if ambiguous:
                prompt_lines.append('Send any ambiguous items separately after confirming.')
            return (
                '\n'.join(prompt_lines),
                {'inline_keyboard': [[
                    {'text': f'Add {total_qty}', 'callback_data': key},
                    {'text': 'Cancel', 'callback_data': cancel_key},
                ]]},
            )

        if has_changes:
            args = {'items': payload_items}
            if isinstance(address_id, str) and address_id:
                args['selectedAddressId'] = address_id
            expected_changes = expected_cart_changes(existing, add_checked=checked)
            succeeded = [False]
            mismatches_holder = [[]]
            after_holder = [None]

            def format_multi(cart_text):
                succeeded[0] = True
                mismatches = verify_cart_changes(after_holder[0], expected_changes)
                mismatches_holder[0] = mismatches
                if mismatches:
                    return format_unconfirmed_change(mismatches, cart_text, extra_lines=skipped_lines)
                return '\n'.join(summary_lines) + '\n\n' + cart_text

            reply_text = self._dispatch_and_reread(
                'update_cart',
                args,
                snapshot,
                unchanged='Nothing was added',
                uncertain=_UNCERTAIN_UPDATE,
                reread_failed=_REREAD_UPDATE,
                format_cart_reply=format_multi,
                capture_env=lambda env: after_holder.__setitem__(0, env),
            )
            if not succeeded[0] or mismatches_holder[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if ambiguous:
            ambiguous_lines = []
            buttons = []
            stored_groups = []
            expiry = time.monotonic() + 600
            try:
                for query, qty, candidates in ambiguous:
                    ambiguous_lines.append(f'Options for "{query}":')
                    entries = {}
                    for idx, candidate in enumerate(candidates, start=1):
                        ambiguous_lines.append(f'{idx}. {candidate.name} ({candidate.pack}) — ₹{candidate.price:g}')
                        key = 'ca_' + secrets.token_urlsafe(16)
                        entries[key] = ('add_item', expiry, candidate, qty, address_id, snapshot)
                        buttons.append([{'text': _short_numbered_btn(idx, candidate.name, candidate.price), 'callback_data': key}])
                    stored_groups.append(self._store_cart_choices(entries))
            except (OSError, RuntimeError):
                self._drop_cart_groups(stored_groups)
                return reply_text + '\n\nCould not prepare selection buttons right now.', None
            return reply_text + '\n\n' + '\n'.join(ambiguous_lines), {'inline_keyboard': buttons}

        return reply_text, None

    def _apply_add_many_confirmed(self, ready_items, address_id, snapshot):
        _, _, existing, err = self._read_cart_items(unchanged='Nothing was added', snapshot=snapshot)
        if err is not None:
            return err, None
        ready_by_spin = {}
        for cand, qty in ready_items:
            if not _valid_qty(qty):
                return _QTY_ERROR, None
            if cand.spin_id in ready_by_spin:
                prev_cand, prev_qty = ready_by_spin[cand.spin_id]
                ready_by_spin[cand.spin_id] = (prev_cand, prev_qty + qty)
            else:
                ready_by_spin[cand.spin_id] = (cand, qty)
        _, checked, payload_items, added_lines, skipped_lines, has_changes = check_and_merge_adds(
            existing, ready_by_spin,
        )
        if not has_changes:
            return ('\n'.join(skipped_lines) if skipped_lines else 'Nothing was added to your cart.'), None
        args = {'items': payload_items}
        if isinstance(address_id, str) and address_id:
            args['selectedAddressId'] = address_id
        summary_lines = added_lines + skipped_lines
        expected_changes = expected_cart_changes(existing, add_checked=checked)
        after_holder = [None]

        def format_multi(cart_text):
            mismatches = verify_cart_changes(after_holder[0], expected_changes)
            if mismatches:
                return format_unconfirmed_change(mismatches, cart_text, extra_lines=skipped_lines)
            return '\n'.join(summary_lines) + '\n\n' + cart_text

        text = self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain=_UNCERTAIN_UPDATE,
            reread_failed=_REREAD_UPDATE,
            format_cart_reply=format_multi,
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
        return text, None

    def _resolve_and_add(self, query, qty, address_id, snapshot):
        try:
            result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
            candidates = product_candidates(result, limit=3, query=query)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError) as exc:
            return _session_error(exc, 'Nothing was added'), None
        except _CART_READ_ERRORS:
            return 'Could not search Swiggy right now. Nothing was added.', None
        if not candidates:
            return 'No available matching product found. Nothing was added to your cart.', None
        if len(candidates) == 1:
            return self._apply_add(candidates[0], qty, address_id, snapshot)
        lines = ['Which item should I add?']
        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for idx, candidate in enumerate(candidates, start=1):
            lines.append(f'{idx}. {candidate.name} ({candidate.pack}) — ₹{candidate.price:g}')
            key = 'ca_' + secrets.token_urlsafe(16)
            entries[key] = ('add_item', expiry, candidate, qty, address_id, snapshot)
            buttons.append([{'text': _short_numbered_btn(idx, candidate.name, candidate.price), 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare options right now. Nothing was added.', None
        return '\n'.join(lines), {'inline_keyboard': buttons}

    def _apply_add(self, candidate, qty, address_id, snapshot, *, confirmed=False):
        if not _valid_qty(qty):
            return _QTY_ERROR, None
        _, _, existing, err = self._read_cart_items(unchanged='Nothing was added', snapshot=snapshot)
        if err is not None:
            return err, None

        payload_items = []
        target_existing_qty = 0
        target_max_q = candidate.max_quantity
        target_sku_id = candidate.sku_id
        for item in existing:
            if item['spinId'] == candidate.spin_id:
                target_existing_qty += item['quantity']
                if target_sku_id is None and item['skuId'] is not None:
                    target_sku_id = item['skuId']
                item_max = item['maxQuantity']
                if item_max is not None:
                    target_max_q = item_max if target_max_q is None else min(target_max_q, item_max)
                continue
            payload_items.append(cart_item_arg(item['spinId'], item['quantity'], item['skuId']))

        stacked_qty = (target_existing_qty + qty) if target_existing_qty > 0 else None
        final_qty = target_existing_qty + qty
        if final_qty > MAX_QUANTITY:
            return (
                f'Cannot add {qty} more — total would exceed the {MAX_QUANTITY} limit '
                f'for {candidate.name} ({candidate.pack}). Please reduce the quantity.'
            ), None
        if target_max_q is not None and final_qty > target_max_q:
            if target_existing_qty > 0:
                return (
                    f'Cannot add {qty} more — Swiggy allows at most {target_max_q} '
                    f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                ), None
            return (
                f'Cannot add {qty} — Swiggy allows at most {target_max_q} '
                f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
            ), None
        payload_items.append(cart_item_arg(candidate.spin_id, final_qty, target_sku_id))

        if not confirmed and final_qty >= CONFIRM_LARGE_QTY:
            key = 'ca_' + secrets.token_urlsafe(16)
            cancel_key = 'cx_' + secrets.token_urlsafe(16)
            expiry = time.monotonic() + 600
            try:
                self._store_cart_choices({
                    key: ('add_item_confirmed', expiry, candidate, qty, address_id, snapshot),
                    cancel_key: ('cancel', expiry, 'Cancelled. Nothing was added.'),
                })
            except (OSError, RuntimeError):
                return 'Could not prepare confirmation right now. Nothing was added.', None
            note = f' (total {final_qty} in cart)' if stacked_qty is not None else ''
            return (
                f'Add {qty} × {candidate.name} ({candidate.pack}){note}?',
                {'inline_keyboard': [[
                    {'text': f'Add {qty}', 'callback_data': key},
                    {'text': 'Cancel', 'callback_data': cancel_key},
                ]]},
            )

        args = {'items': payload_items}
        if isinstance(address_id, str) and address_id:
            args['selectedAddressId'] = address_id

        expected_changes = expected_cart_changes(existing, add_checked={candidate.spin_id: (candidate, qty)})
        after_holder = [None]
        mismatches_holder = [[]]
        note = f' (now {stacked_qty} in cart)' if stacked_qty is not None else ''

        def format_add(cart_text):
            mismatches = verify_cart_changes(after_holder[0], expected_changes)
            mismatches_holder[0] = mismatches
            if mismatches:
                return format_unconfirmed_change(mismatches, cart_text)
            return f'Added {candidate.name} ({candidate.pack}) × {qty}{note}.\n\n{cart_text}'

        text = self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain=_UNCERTAIN_UPDATE,
            reread_failed=_REREAD_UPDATE,
            format_cart_reply=format_add,
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
        if after_holder[0] is not None and not mismatches_holder[0]:
            return self._attach_cart_controls(text, after_holder[0], snapshot)
        return text, None

    def remove(self, query, qty=None):
        if qty is not None and not _valid_qty(qty):
            return _QTY_ERROR, None
        snapshot, _, items, err = self._read_cart_items(unchanged='Nothing was removed')
        if err is not None:
            return err, None

        if not items:
            return 'Your Swiggy cart is empty. Nothing was removed.', None
        matches = match_cart_items(items, query)
        if not matches:
            return f'Could not find "{query}" in your cart. Nothing was removed.', None
        if len(matches) == 1:
            return self._apply_remove(matches[0]['spinId'], qty, snapshot, existing=items)

        lines = ['Which item should I remove?']
        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for idx, item in enumerate(matches[:3], start=1):
            lines.append(f'{idx}. {_item_label(item, with_qty=True)}')
            key = 'cr_' + secrets.token_urlsafe(16)
            entries[key] = ('remove_item', expiry, item['spinId'], qty, snapshot)
            buttons.append([{'text': _short_numbered_btn(idx, item['itemName']), 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare options right now. Nothing was removed.', None
        return '\n'.join(lines), {'inline_keyboard': buttons}

    def remove_many(self, items):
        if not items or len(items) > MAX_MULTI_ITEMS:
            return f'Please send up to {MAX_MULTI_ITEMS} items at a time.', None
        for _query, qty in items:
            if qty is not None and not _valid_qty(qty):
                return _QTY_ERROR, None
        snapshot, cart_env, existing, err = self._read_cart_items(unchanged='Nothing was removed')
        if err is not None:
            return err, None

        if not existing:
            return 'Your Swiggy cart is empty. Nothing was removed.', None

        remove_by_spin = {}
        ambiguous = []
        skipped_lines = []
        for query, qty in items:
            matches = match_cart_items(existing, query)
            if not matches:
                skipped_lines.append(f'- Could not find "{query}" in your cart.')
                continue
            if len(matches) == 1:
                spin_id = matches[0]['spinId']
                if spin_id not in remove_by_spin:
                    remove_by_spin[spin_id] = qty
                elif remove_by_spin[spin_id] is None or qty is None:
                    remove_by_spin[spin_id] = None
                else:
                    remove_by_spin[spin_id] += qty
                continue
            ambiguous.append((query, qty, matches[:3]))

        payload_items = []
        removed_lines = []
        for item in existing:
            spin_id = item['spinId']
            if spin_id not in remove_by_spin:
                payload_items.append(cart_item_arg(spin_id, item['quantity'], item['skuId']))
                continue
            req_qty = remove_by_spin[spin_id]
            label = _item_label(item)
            if req_qty is None or req_qty >= item['quantity']:
                removed_qty = item['quantity']
            else:
                removed_qty = req_qty
                payload_items.append(cart_item_arg(spin_id, item['quantity'] - req_qty, item['skuId']))
            removed_lines.append(f'- Removed {label} × {removed_qty}.')

        summary_lines = removed_lines + skipped_lines
        for query, _qty, _matches in ambiguous:
            summary_lines.append(f'- Please pick which "{query}" to remove below.')

        if remove_by_spin:
            expected_changes = expected_cart_changes(existing, remove_by_spin=remove_by_spin)
            succeeded = [False]
            mismatches_holder = [[]]
            after_holder = [None]

            def format_multi(cart_text):
                succeeded[0] = True
                mismatches = verify_cart_changes(after_holder[0], expected_changes)
                mismatches_holder[0] = mismatches
                if mismatches:
                    return format_unconfirmed_change(mismatches, cart_text, extra_lines=skipped_lines)
                return '\n'.join(summary_lines) + '\n\n' + cart_text

            reply_text = self._dispatch_and_reread(
                'update_cart',
                {'items': payload_items},
                snapshot,
                unchanged='Nothing was removed',
                uncertain=_UNCERTAIN_UPDATE,
                reread_failed=_REREAD_UPDATE,
                format_cart_reply=format_multi,
                capture_env=lambda env: after_holder.__setitem__(0, env),
            )
            if not succeeded[0] or mismatches_holder[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if ambiguous:
            ambiguous_lines = []
            buttons = []
            stored_groups = []
            expiry = time.monotonic() + 600
            try:
                for query, qty, matches in ambiguous:
                    ambiguous_lines.append(f'Options for "{query}":')
                    entries = {}
                    for idx, item in enumerate(matches, start=1):
                        ambiguous_lines.append(f'{idx}. {_item_label(item, with_qty=True)}')
                        key = 'cr_' + secrets.token_urlsafe(16)
                        entries[key] = ('remove_item', expiry, item['spinId'], qty, snapshot)
                        buttons.append([{'text': _short_numbered_btn(idx, item['itemName']), 'callback_data': key}])
                    stored_groups.append(self._store_cart_choices(entries))
            except (OSError, RuntimeError):
                self._drop_cart_groups(stored_groups)
                return reply_text + '\n\nCould not prepare selection buttons right now.', None
            return reply_text + '\n\n' + '\n'.join(ambiguous_lines), {'inline_keyboard': buttons}

        return reply_text, None

    def _apply_remove(self, target_spin_id, qty, snapshot, *, existing=None):
        if qty is not None and not _valid_qty(qty):
            return _QTY_ERROR, None
        if existing is None:
            _, _, existing, err = self._read_cart_items(unchanged='Nothing was removed', snapshot=snapshot)
            if err is not None:
                return err, None

        payload_items = []
        removed_label = None
        removed_qty = None
        for item in existing:
            if item['spinId'] == target_spin_id:
                removed_label = _item_label(item)
                if qty is None or qty >= item['quantity']:
                    removed_qty = item['quantity']
                    continue
                removed_qty = qty
                payload_items.append(cart_item_arg(item['spinId'], item['quantity'] - qty, item['skuId']))
            else:
                payload_items.append(cart_item_arg(item['spinId'], item['quantity'], item['skuId']))

        if removed_label is None:
            return 'That item is no longer in your cart. Nothing was changed.', None

        expected_changes = expected_cart_changes(existing, remove_by_spin={target_spin_id: qty})
        after_holder = [None]
        mismatches_holder = [[]]

        def format_remove(cart_text):
            mismatches = verify_cart_changes(after_holder[0], expected_changes)
            mismatches_holder[0] = mismatches
            if mismatches:
                return format_unconfirmed_change(mismatches, cart_text)
            return f'Removed {removed_label} × {removed_qty}.\n\n{cart_text}'

        text = self._dispatch_and_reread(
            'update_cart',
            {'items': payload_items},
            snapshot,
            unchanged='Nothing was removed',
            uncertain=_UNCERTAIN_UPDATE,
            reread_failed=_REREAD_UPDATE,
            format_cart_reply=format_remove,
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
        if after_holder[0] is not None and not mismatches_holder[0]:
            return self._attach_cart_controls(text, after_holder[0], snapshot)
        return text, None

    def request_clear(self):
        try:
            snapshot, cart_env = self._call('get_cart', {}, with_snapshot=True)
            data = cart_env.get('data') if isinstance(cart_env, dict) and cart_env.get('success') is True else None
            items = data.get('items') if isinstance(data, dict) else None
            if not isinstance(items, list):
                raise SwiggyToolError('Swiggy returned invalid cart')
        except ChoiceExpired:
            return 'Connection changed. Your cart was not cleared — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _CART_READ_ERRORS:
            return 'Could not read your cart right now. Nothing was cleared.', None

        if not items:
            return 'Your Swiggy cart is empty.', None

        key = 'cc_' + secrets.token_urlsafe(16)
        cancel_key = 'cx_' + secrets.token_urlsafe(16)
        expiry = time.monotonic() + 600
        try:
            self._store_cart_choices({
                key: ('clear_cart', expiry, snapshot),
                cancel_key: ('cancel', expiry, 'Cancelled. Your cart was not cleared.'),
            })
        except (OSError, RuntimeError):
            return 'Could not prepare confirmation right now. Nothing was cleared.', None
        count = len(items)
        word = 'item' if count == 1 else 'items'
        return (
            f'Clear all {count} {word} from your Swiggy cart?',
            {'inline_keyboard': [[
                {'text': 'Clear cart', 'callback_data': key},
                {'text': 'Cancel', 'callback_data': cancel_key},
            ]]},
        )

    def _apply_clear(self, snapshot):
        def format_clear(cart_text):
            if cart_text == 'Your Swiggy cart is empty.':
                return f'Cart cleared.\n\n{cart_text}'
            return f'I asked Swiggy to clear your cart, but it is not empty yet:\n\n{cart_text}'

        return self._dispatch_and_reread(
            'clear_cart',
            {},
            snapshot,
            unchanged='Your cart was not cleared',
            uncertain='Could not confirm clearing your cart with Swiggy. Please check your cart before trying again.',
            reread_failed=(
                'Sent the clear request to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            ),
            format_cart_reply=format_clear,
        )
