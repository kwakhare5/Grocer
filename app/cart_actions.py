"""Cart add, remove, and clear flows with confirmation checks."""

import secrets
import time
from concurrent.futures import ThreadPoolExecutor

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
            self._store_cart_choices(entries)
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

        def _search_one(item):
            query, qty = item
            try:
                result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
                return query, qty, product_candidates(result, limit=3, query=query), None
            except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, *_CART_READ_ERRORS) as exc:
                return query, qty, None, exc

        if len(normalized_items) == 1:
            search_outcomes = [_search_one(normalized_items[0])]
        else:
            with ThreadPoolExecutor(max_workers=len(normalized_items)) as pool:
                search_outcomes = list(pool.map(_search_one, normalized_items))

        for exc_type in (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError):
            for _query, _qty, _candidates, exc in search_outcomes:
                if isinstance(exc, exc_type):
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

        payload_items, added_lines, limit_skipped, has_changes = merge_cart_add_items(existing, ready_by_spin)
        skipped_lines.extend(limit_skipped)
        summary_lines = added_lines + skipped_lines
        for query, _qty, _candidates in ambiguous:
            summary_lines.append(f'- Please pick which "{query}" to add below.')

        if has_changes:
            args = {'items': payload_items}
            if isinstance(address_id, str) and address_id:
                args['selectedAddressId'] = address_id
            succeeded = [False]

            def format_multi(cart_text):
                succeeded[0] = True
                return '\n'.join(summary_lines) + '\n\n' + cart_text

            reply_text = self._dispatch_and_reread(
                'update_cart',
                args,
                snapshot,
                unchanged='Nothing was added',
                uncertain=_UNCERTAIN_UPDATE,
                reread_failed=_REREAD_UPDATE,
                format_cart_reply=format_multi,
            )
            if not succeeded[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if ambiguous:
            ambiguous_lines = []
            buttons = []
            expiry = time.monotonic() + 600
            try:
                for query, qty, candidates in ambiguous:
                    entries = {}
                    for idx, candidate in enumerate(candidates, start=1):
                        ambiguous_lines.append(f'{idx}. {candidate.name} ({candidate.pack}) — ₹{candidate.price:g}')
                        key = 'ca_' + secrets.token_urlsafe(16)
                        entries[key] = ('add_item', expiry, candidate, qty, address_id, snapshot)
                        buttons.append([{'text': _short_numbered_btn(idx, candidate.name, candidate.price), 'callback_data': key}])
                    self._store_cart_choices(entries)
            except (OSError, RuntimeError):
                return reply_text + '\n\nCould not prepare selection buttons right now.', None
            return reply_text + '\n\n' + '\n'.join(ambiguous_lines), {'inline_keyboard': buttons}

        return reply_text, None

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
        found = False
        stacked_qty = None
        for item in existing:
            item_qty = item['quantity']
            if item['spinId'] == candidate.spin_id:
                found = True
                new_qty = item_qty + qty
                max_q = candidate.max_quantity or item['maxQuantity']
                if max_q is not None and new_qty > max_q:
                    return (
                        f'Cannot add {qty} more — Swiggy allows at most {max_q} '
                        f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                    ), None
                stacked_qty = new_qty
                item_qty = new_qty
            payload_items.append(cart_item_arg(item['spinId'], item_qty, item['skuId']))
        if not found:
            if candidate.max_quantity is not None and qty > candidate.max_quantity:
                return (
                    f'Cannot add {qty} — Swiggy allows at most {candidate.max_quantity} '
                    f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                ), None
            payload_items.append(cart_item_arg(candidate.spin_id, qty, candidate.sku_id))

        final_qty = stacked_qty if stacked_qty is not None else qty
        if not confirmed and (qty >= CONFIRM_LARGE_QTY or (stacked_qty is not None and stacked_qty > CONFIRM_LARGE_QTY)):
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

        after_holder = [None]
        note = f' (now {stacked_qty} in cart)' if stacked_qty is not None else ''
        text = self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain=_UNCERTAIN_UPDATE,
            reread_failed=_REREAD_UPDATE,
            format_cart_reply=lambda cart_text: f'Added {candidate.name} ({candidate.pack}) × {qty}{note}.\n\n{cart_text}',
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
        if after_holder[0] is not None:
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
            succeeded = [False]

            def format_multi(cart_text):
                succeeded[0] = True
                return '\n'.join(summary_lines) + '\n\n' + cart_text

            reply_text = self._dispatch_and_reread(
                'update_cart',
                {'items': payload_items},
                snapshot,
                unchanged='Nothing was removed',
                uncertain=_UNCERTAIN_UPDATE,
                reread_failed=_REREAD_UPDATE,
                format_cart_reply=format_multi,
            )
            if not succeeded[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if ambiguous:
            ambiguous_lines = []
            buttons = []
            expiry = time.monotonic() + 600
            try:
                for query, qty, matches in ambiguous:
                    entries = {}
                    for idx, item in enumerate(matches, start=1):
                        ambiguous_lines.append(f'{idx}. {_item_label(item, with_qty=True)}')
                        key = 'cr_' + secrets.token_urlsafe(16)
                        entries[key] = ('remove_item', expiry, item['spinId'], qty, snapshot)
                        buttons.append([{'text': _short_numbered_btn(idx, item['itemName']), 'callback_data': key}])
                    self._store_cart_choices(entries)
            except (OSError, RuntimeError):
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

        after_holder = [None]
        text = self._dispatch_and_reread(
            'update_cart',
            {'items': payload_items},
            snapshot,
            unchanged='Nothing was removed',
            uncertain=_UNCERTAIN_UPDATE,
            reread_failed=_REREAD_UPDATE,
            format_cart_reply=lambda cart_text: f'Removed {removed_label} × {removed_qty}.\n\n{cart_text}',
            capture_env=lambda env: after_holder.__setitem__(0, env),
        )
        if after_holder[0] is not None:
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
