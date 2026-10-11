"""Read-only single-user shopping flow; address choices remain in memory."""

import secrets
import threading
import time
from dataclasses import replace
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.conversation import MAX_MULTI_ITEMS, MAX_QUANTITY
from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    cart_item_arg,
    cart_write_items,
    format_cart,
    match_cart_items,
    product_candidates,
    select_address,
    select_product,
)
from app.local_signin import refresh_token


class ReconnectRequired(Exception):
    pass


class ChoiceExpired(Exception):
    pass


def _rate_limit_message(exc):
    if exc.retry_after is not None:
        unit = 'second' if exc.retry_after == 1 else 'seconds'
        return f'Swiggy is busy right now. Please wait about {exc.retry_after} {unit} and try again.'
    return 'Swiggy is busy right now. Please wait a moment and try again.'


class Shopping:
    def __init__(self, store, *, interpreter=None):
        self._store = store
        self._interpreter = interpreter
        self._lock = threading.Lock()
        self._choices = {}
        self._timer = None
        self._cart_choices = {}
        self._cart_timers = {}
        self._refresh_lock = threading.Lock()

    def _clear(self, generation):
        with self._lock:
            if self._timer is generation:
                self._choices = {}
                self._timer = None

    def _clear_cart_group(self, group_id, generation):
        with self._lock:
            if self._cart_timers.get(group_id) is generation:
                self._cart_timers.pop(group_id, None)
                self._cart_choices = {
                    key: entry for key, entry in self._cart_choices.items() if entry[0] != group_id
                }

    def _store_cart_choices(self, entries):
        group_id = secrets.token_urlsafe(8)
        with self._lock:
            timer = threading.Timer(600, lambda: self._clear_cart_group(group_id, timer))
            timer.daemon = True
            self._cart_timers[group_id] = timer
            for key, payload in entries.items():
                self._cart_choices[key] = (group_id, payload)
            try:
                timer.start()
            except (OSError, RuntimeError):
                self._cart_timers.pop(group_id, None)
                for key in entries:
                    self._cart_choices.pop(key, None)
                raise

    def _connection(self, expected_snapshot=None):
        user = self._store.allowed_user_id
        snapshot = self._store.snapshot(user)
        if snapshot is None:
            raise ReconnectRequired()
        if expected_snapshot is not None and snapshot != expected_snapshot:
            raise ChoiceExpired()
        connection = self._store.load_snapshot(user, snapshot)
        if connection.expires_at is None or connection.refresh_uncertain:
            raise ReconnectRequired()
        if connection.expires_at <= time.time() + 60:
            return self._refresh(snapshot, strict=expected_snapshot is not None)
        return snapshot, connection

    def _refresh(self, old_snapshot, *, strict=False):
        with self._refresh_lock:
            user = self._store.allowed_user_id
            snapshot = self._store.snapshot(user)
            if snapshot is None:
                raise ReconnectRequired()
            connection = self._store.load_snapshot(user, snapshot)
            if snapshot != old_snapshot:
                if strict:
                    raise ChoiceExpired()
                if connection.refresh_uncertain or connection.expires_at is None or connection.expires_at <= time.time() + 60:
                    raise ReconnectRequired()
                return snapshot, connection
            if connection.refresh_uncertain or connection.refresh_token is None:
                raise ReconnectRequired()
            try:
                # Mark before contacting Swiggy so a lost response stays blocked after restart.
                marked = self._store.replace_if_current(user, snapshot, replace(connection, refresh_uncertain=True))
                if marked is None:
                    raise ReconnectRequired()
                updated = refresh_token(connection.refresh_token)
                new_snapshot = self._store.replace_if_current(user, marked, updated)
                if new_snapshot is None:
                    raise ReconnectRequired()
                return new_snapshot, updated
            except (URLError, OSError, TimeoutError, psycopg.Error, ValueError):
                raise ReconnectRequired() from None

    def _call(self, name, args, *, expected_snapshot=None, with_snapshot=False):
        snapshot, connection = self._connection(expected_snapshot)
        def check_current():
            if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                raise ChoiceExpired()
        try:
            result = InstamartClient(connection.access_token).call(name, args, before_dispatch=check_current)
            check_current()
            return (snapshot, result) if with_snapshot else result
        except HTTPError as exc:
            if exc.code != 401:
                raise
        except SwiggyAuthError:
            pass
        snapshot, connection = self._refresh(snapshot, strict=expected_snapshot is not None)
        result = InstamartClient(connection.access_token).call(name, args, before_dispatch=check_current)
        check_current()
        return (snapshot, result) if with_snapshot else result

    def _write_call(self, name, args, *, expected_snapshot, on_dispatch):
        snapshot, connection = self._connection(expected_snapshot)

        def check_current():
            if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                raise ChoiceExpired()

        return InstamartClient(connection.access_token).call_cart_write(
            name,
            args,
            before_dispatch=check_current,
            on_dispatch=on_dispatch,
        )

    def search(self, text):
        raw = text.strip()
        if not raw or len(raw) > 200 or raw.startswith('/'):
            return 'Please send a product name.', None
        if self._interpreter is not None:
            outcome = self._interpreter.interpret(raw)
            if outcome.kind == 'cart_lookup':
                return self.cart(), None
            if outcome.kind == 'cart_add':
                if outcome.items is not None:
                    return self.add_many(outcome.items)
                return self.add(outcome.query, outcome.quantity or 1)
            if outcome.kind == 'cart_remove':
                if outcome.items is not None:
                    return self.remove_many(outcome.items)
                return self.remove(outcome.query, outcome.quantity)
            if outcome.kind == 'cart_clear':
                return self.request_clear()
            if outcome.kind == 'clarify':
                return outcome.prompt or 'Which product would you like me to look up?', None
            if outcome.kind == 'write_blocked':
                return (
                    'Orders, checkout, reorders, and account changes are not enabled yet. '
                    'I can look up products, check your cart and bill, add or remove up to 3 items, '
                    'and clear your cart with confirmation.'
                ), None
            if outcome.kind == 'not_yet_supported':
                return (
                    'I cannot check your orders, tracking, or support yet. '
                    'I can look up products, check your cart and bill, add or remove up to 3 items, '
                    'and clear your cart with confirmation.'
                ), None
            if outcome.kind == 'chat_help':
                return (
                    'Hi! Ask me to look up a grocery item, check your cart and bill, '
                    'add or remove up to 3 items, or clear your cart.'
                ), None
            if outcome.kind == 'privacy_blocked':
                return 'Please remove phone numbers or email addresses before sending your message.', None
            if outcome.kind != 'search' or not outcome.query:
                return 'I could not understand that right now. Please try again in a moment.', None
            query = outcome.query
        else:
            query = raw
        try:
            snapshot, addresses = self._call('get_addresses', {}, with_snapshot=True)
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected = select_address(addresses)
            if selected:
                return self._find(query, selected, snapshot), None
            with self._lock:
                if self._timer is not None:
                    self._timer.cancel()
                self._choices = {}
                buttons = []
                for address_id, label in choices:
                    key = 'a_' + secrets.token_urlsafe(16)
                    self._choices[key] = (time.monotonic() + 600, query, address_id, snapshot)
                    buttons.append([{'text': label[:60], 'callback_data': key}])
                timer = threading.Timer(600, lambda: self._clear(timer))
                timer.daemon = True
                self._timer = timer
                try:
                    timer.start()
                except (OSError, RuntimeError):
                    self._choices = {}
                    raise
            return 'Choose a delivery address:', {'inline_keyboard': buttons}
        except ChoiceExpired:
            return 'Connection changed. Please search again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError):
            return 'Could not search Swiggy. Check your connection and try again.', None

    def choose(self, key):
        with self._lock:
            choice = self._choices.get(key)
            if choice is None:
                return 'That choice expired. Please search again.'
            self._choices = {}
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
        if time.monotonic() >= choice[0]:
            return 'That choice expired. Please search again.'
        try:
            return self._find(choice[1], choice[2], choice[3])
        except ChoiceExpired:
            return 'That choice expired. Please search again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc)
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not search Swiggy. Check your connection and try again.'

    def cart(self):
        try:
            result = self._call('get_cart', {})
            return format_cart(result)
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc)
        except (ChoiceExpired, SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart right now. Please try again.'

    def add(self, query, qty=1):
        if type(qty) is not int or not (1 <= qty <= MAX_QUANTITY):
            return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.', None
        try:
            snapshot, addresses = self._call('get_addresses', {}, with_snapshot=True)
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected = select_address(addresses)
            if selected:
                return self._resolve_and_add(query, qty, selected, snapshot)
            entries = {}
            buttons = []
            expiry = time.monotonic() + 600
            for address_id, label in choices:
                key = 'ca_' + secrets.token_urlsafe(16)
                entries[key] = ('add_address', expiry, query, qty, address_id, snapshot)
                buttons.append([{'text': label[:60], 'callback_data': key}])
            self._store_cart_choices(entries)
            return 'Choose a delivery address before adding to your cart:', {'inline_keyboard': buttons}
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError):
            return 'Could not check your addresses right now. Nothing was added.', None

    def add_many(self, items):
        if not items or len(items) > MAX_MULTI_ITEMS:
            return f'Please send up to {MAX_MULTI_ITEMS} items at a time.', None
        normalized = []
        for query, raw_qty in items:
            qty = 1 if raw_qty is None else raw_qty
            if type(qty) is not int or not (1 <= qty <= MAX_QUANTITY):
                return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.', None
            normalized.append((query, qty))
        try:
            snapshot, addresses = self._call('get_addresses', {}, with_snapshot=True)
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected = select_address(addresses)
            if selected:
                return self._resolve_and_add_many(normalized, selected, snapshot)
            entries = {}
            buttons = []
            expiry = time.monotonic() + 600
            for address_id, label in choices:
                key = 'ca_' + secrets.token_urlsafe(16)
                entries[key] = ('add_many_address', expiry, tuple(normalized), address_id, snapshot)
                buttons.append([{'text': label[:60], 'callback_data': key}])
            self._store_cart_choices(entries)
            return 'Choose a delivery address before adding to your cart:', {'inline_keyboard': buttons}
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError):
            return 'Could not check your addresses right now. Nothing was added.', None

    def _resolve_and_add_many(self, normalized_items, address_id, snapshot):
        try:
            cart_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            existing = cart_write_items(cart_env)
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart safely before adding. Nothing was changed.', None

        ready_by_spin = {}
        ambiguous = []
        skipped_lines = []
        for query, qty in normalized_items:
            try:
                result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
                candidates = product_candidates(result, limit=3)
            except ChoiceExpired:
                return 'Connection changed. Nothing was added — please try again.', None
            except ReconnectRequired:
                return 'Please sign in to Swiggy again. Nothing was added.', None
            except SwiggyRateLimitError as exc:
                return _rate_limit_message(exc), None
            except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
                skipped_lines.append(f'- Could not search for "{query}".')
                continue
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

        existing_by_spin = {item['spinId']: item for item in existing}
        checked_ready = {}
        added_lines = []
        for spin_id, (cand, add_qty) in ready_by_spin.items():
            existing_item = existing_by_spin.get(spin_id)
            existing_qty = existing_item['quantity'] if existing_item is not None else 0
            max_q = cand.max_quantity or (existing_item['maxQuantity'] if existing_item is not None else None)
            if max_q is not None and existing_qty + add_qty > max_q:
                skipped_lines.append(
                    f'- Cannot add {add_qty} of {cand.name} ({cand.pack}) — Swiggy allows at most {max_q}.'
                )
                continue
            checked_ready[spin_id] = (cand, add_qty)
            added_lines.append(f'- Added {cand.name} ({cand.pack}) × {add_qty}.')

        summary_lines = added_lines + skipped_lines
        if ambiguous:
            for query, _qty, _candidates in ambiguous:
                summary_lines.append(f'- Please pick which "{query}" to add below.')

        if checked_ready:
            payload_items = []
            handled = set()
            for item in existing:
                item_qty = item['quantity']
                if item['spinId'] in checked_ready:
                    item_qty += checked_ready[item['spinId']][1]
                    handled.add(item['spinId'])
                payload_items.append(cart_item_arg(item['spinId'], item_qty, item['skuId']))
            for spin_id, (cand, add_qty) in checked_ready.items():
                if spin_id not in handled:
                    payload_items.append(cart_item_arg(cand.spin_id, add_qty, cand.sku_id))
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
                uncertain='I could not confirm that cart update with Swiggy. Please check your cart before trying again.',
                reread_failed=(
                    'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                    'Please check your cart before trying again.'
                ),
                format_cart_reply=format_multi,
            )
            if not succeeded[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if not ambiguous:
            return reply_text, None

        buttons = []
        expiry = time.monotonic() + 600
        try:
            for query, qty, candidates in ambiguous:
                entries = {}
                prefix = query[:18].strip()
                for candidate in candidates:
                    key = 'ca_' + secrets.token_urlsafe(16)
                    entries[key] = ('add_item', expiry, candidate, qty, address_id, snapshot)
                    label = f'{prefix}: {candidate.name} ({candidate.pack}) — ₹{candidate.price:g}'
                    buttons.append([{'text': label[:60], 'callback_data': key}])
                self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return reply_text + '\n\nCould not prepare selection buttons right now.', None
        return reply_text, {'inline_keyboard': buttons}

    def choose_cart_action(self, key):
        with self._lock:
            stored = self._cart_choices.get(key)
            if stored is None:
                return 'That choice expired. Nothing was changed — please try again.', None
            group_id, choice = stored
            self._cart_choices = {
                k: v for k, v in self._cart_choices.items() if v[0] != group_id
            }
            timer = self._cart_timers.pop(group_id, None)
            if timer is not None:
                timer.cancel()
        if time.monotonic() >= choice[1]:
            return 'That choice expired. Nothing was changed — please try again.', None
        kind = choice[0]
        if kind == 'add_address':
            _, _, query, qty, address_id, snapshot = choice
            return self._resolve_and_add(query, qty, address_id, snapshot)
        if kind == 'add_many_address':
            _, _, items, address_id, snapshot = choice
            return self._resolve_and_add_many(items, address_id, snapshot)
        if kind == 'add_item':
            _, _, candidate, qty, address_id, snapshot = choice
            return self._apply_add(candidate, qty, address_id, snapshot), None
        if kind == 'remove_item':
            _, _, spin_id, qty, snapshot = choice
            return self._apply_remove(spin_id, qty, snapshot), None
        if kind == 'clear_cart':
            _, _, snapshot = choice
            return self._apply_clear(snapshot), None
        return 'That choice expired. Nothing was changed — please try again.', None

    def _resolve_and_add(self, query, qty, address_id, snapshot):
        try:
            result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
            candidates = product_candidates(result, limit=3)
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not search Swiggy right now. Nothing was added.', None
        if not candidates:
            return 'No available matching product found. Nothing was added to your cart.', None
        if len(candidates) == 1:
            return self._apply_add(candidates[0], qty, address_id, snapshot), None
        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for candidate in candidates:
            key = 'ca_' + secrets.token_urlsafe(16)
            entries[key] = ('add_item', expiry, candidate, qty, address_id, snapshot)
            label = f'{candidate.name} ({candidate.pack}) — ₹{candidate.price:g}'
            buttons.append([{'text': label[:60], 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare options right now. Nothing was added.', None
        return 'Which item should I add to your cart?', {'inline_keyboard': buttons}

    def _dispatch_and_reread(
        self,
        tool_name,
        args,
        snapshot,
        *,
        unchanged,
        uncertain,
        reread_failed,
        format_cart_reply,
    ):
        dispatched = False

        def mark_dispatched():
            nonlocal dispatched
            dispatched = True

        try:
            self._write_call(tool_name, args, expected_snapshot=snapshot, on_dispatch=mark_dispatched)
        except ChoiceExpired:
            if not dispatched:
                return f'Connection changed. {unchanged} — please try again.'
            return uncertain
        except ReconnectRequired:
            if not dispatched:
                return f'Please sign in to Swiggy again. {unchanged}.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except SwiggyRateLimitError as exc:
            if not dispatched:
                return _rate_limit_message(exc)
            return _rate_limit_message(exc) + ' Check your cart before trying again.'
        except (SwiggyAuthError, HTTPError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (401, 403):
                return uncertain
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return uncertain

        try:
            after_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            cart_text = format_cart(after_env)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, SwiggyToolError,
                URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return reread_failed
        return format_cart_reply(cart_text)

    def _apply_add(self, candidate, qty, address_id, snapshot):
        if type(qty) is not int or not (1 <= qty <= MAX_QUANTITY):
            return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.'
        try:
            cart_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            existing = cart_write_items(cart_env)
        except ChoiceExpired:
            return 'Connection changed. Nothing was added — please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was added.'
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc)
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart safely before adding. Nothing was changed.'

        payload_items = []
        found = False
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
                    )
                item_qty = new_qty
            payload_items.append(cart_item_arg(item['spinId'], item_qty, item['skuId']))
        if not found:
            if candidate.max_quantity is not None and qty > candidate.max_quantity:
                return (
                    f'Cannot add {qty} — Swiggy allows at most {candidate.max_quantity} '
                    f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                )
            payload_items.append(cart_item_arg(candidate.spin_id, qty, candidate.sku_id))

        args = {'items': payload_items}
        if isinstance(address_id, str) and address_id:
            args['selectedAddressId'] = address_id

        return self._dispatch_and_reread(
            'update_cart',
            args,
            snapshot,
            unchanged='Nothing was added',
            uncertain='I could not confirm that cart update with Swiggy. Please check your cart before trying again.',
            reread_failed=(
                'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            ),
            format_cart_reply=lambda cart_text: f'Added {candidate.name} ({candidate.pack}) × {qty}.\n\n{cart_text}',
        )

    def remove(self, query, qty=None):
        if qty is not None and (type(qty) is not int or not (1 <= qty <= MAX_QUANTITY)):
            return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.', None
        try:
            snapshot, cart_env = self._call('get_cart', {}, with_snapshot=True)
            items = cart_write_items(cart_env)
        except ChoiceExpired:
            return 'Connection changed. Nothing was removed — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was removed.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart safely before removing. Nothing was changed.', None

        if not items:
            return 'Your Swiggy cart is empty. Nothing was removed.', None
        matches = match_cart_items(items, query)
        if not matches:
            return f'Could not find "{query}" in your cart. Nothing was removed.', None
        if len(matches) == 1:
            return self._apply_remove(matches[0]['spinId'], qty, snapshot, existing=items), None

        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for item in matches[:3]:
            key = 'cr_' + secrets.token_urlsafe(16)
            entries[key] = ('remove_item', expiry, item['spinId'], qty, snapshot)
            variant = item['itemVariant']
            label = f"{item['itemName']} ({variant}) × {item['quantity']}" if variant else f"{item['itemName']} × {item['quantity']}"
            buttons.append([{'text': label[:60], 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare options right now. Nothing was removed.', None
        return 'Which item should I remove from your cart?', {'inline_keyboard': buttons}

    def remove_many(self, items):
        if not items or len(items) > MAX_MULTI_ITEMS:
            return f'Please send up to {MAX_MULTI_ITEMS} items at a time.', None
        for _query, qty in items:
            if qty is not None and (type(qty) is not int or not (1 <= qty <= MAX_QUANTITY)):
                return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.', None
        try:
            snapshot, cart_env = self._call('get_cart', {}, with_snapshot=True)
            existing = cart_write_items(cart_env)
        except ChoiceExpired:
            return 'Connection changed. Nothing was removed — please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. Nothing was removed.', None
        except SwiggyRateLimitError as exc:
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart safely before removing. Nothing was changed.', None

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
            variant = item['itemVariant']
            label = f"{item['itemName']} ({variant})" if variant else item['itemName']
            if req_qty is None or req_qty >= item['quantity']:
                removed_qty = item['quantity']
            else:
                removed_qty = req_qty
                payload_items.append(cart_item_arg(spin_id, item['quantity'] - req_qty, item['skuId']))
            removed_lines.append(f'- Removed {label} × {removed_qty}.')

        summary_lines = removed_lines + skipped_lines
        if ambiguous:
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
                uncertain='I could not confirm that cart update with Swiggy. Please check your cart before trying again.',
                reread_failed=(
                    'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                    'Please check your cart before trying again.'
                ),
                format_cart_reply=format_multi,
            )
            if not succeeded[0]:
                return reply_text, None
        else:
            cart_text = format_cart(cart_env)
            reply_text = ('\n'.join(summary_lines) + '\n\n' + cart_text) if summary_lines else cart_text

        if not ambiguous:
            return reply_text, None

        buttons = []
        expiry = time.monotonic() + 600
        try:
            for query, qty, matches in ambiguous:
                entries = {}
                prefix = query[:18].strip()
                for item in matches:
                    key = 'cr_' + secrets.token_urlsafe(16)
                    entries[key] = ('remove_item', expiry, item['spinId'], qty, snapshot)
                    variant = item['itemVariant']
                    item_label = (
                        f"{item['itemName']} ({variant}) × {item['quantity']}"
                        if variant else f"{item['itemName']} × {item['quantity']}"
                    )
                    buttons.append([{'text': f'{prefix}: {item_label}'[:60], 'callback_data': key}])
                self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return reply_text + '\n\nCould not prepare selection buttons right now.', None
        return reply_text, {'inline_keyboard': buttons}

    def _apply_remove(self, target_spin_id, qty, snapshot, *, existing=None):
        if qty is not None and (type(qty) is not int or not (1 <= qty <= MAX_QUANTITY)):
            return f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.'
        if existing is None:
            try:
                cart_env = self._call('get_cart', {}, expected_snapshot=snapshot)
                existing = cart_write_items(cart_env)
            except ChoiceExpired:
                return 'Connection changed. Nothing was removed — please try again.'
            except ReconnectRequired:
                return 'Please sign in to Swiggy again. Nothing was removed.'
            except SwiggyRateLimitError as exc:
                return _rate_limit_message(exc)
            except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
                return 'Could not read your cart safely before removing. Nothing was changed.'

        payload_items = []
        removed_label = None
        removed_qty = None
        for item in existing:
            if item['spinId'] == target_spin_id:
                variant = item['itemVariant']
                removed_label = f"{item['itemName']} ({variant})" if variant else item['itemName']
                if qty is None or qty >= item['quantity']:
                    removed_qty = item['quantity']
                    continue
                removed_qty = qty
                payload_items.append(cart_item_arg(item['spinId'], item['quantity'] - qty, item['skuId']))
            else:
                payload_items.append(cart_item_arg(item['spinId'], item['quantity'], item['skuId']))

        if removed_label is None:
            return 'That item is no longer in your cart. Nothing was changed.'

        return self._dispatch_and_reread(
            'update_cart',
            {'items': payload_items},
            snapshot,
            unchanged='Nothing was removed',
            uncertain='I could not confirm that cart update with Swiggy. Please check your cart before trying again.',
            reread_failed=(
                'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            ),
            format_cart_reply=lambda cart_text: f'Removed {removed_label} × {removed_qty}.\n\n{cart_text}',
        )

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
            return _rate_limit_message(exc), None
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart right now. Nothing was cleared.', None

        if not items:
            return 'Your Swiggy cart is empty.', None

        key = 'cc_' + secrets.token_urlsafe(16)
        expiry = time.monotonic() + 600
        try:
            self._store_cart_choices({key: ('clear_cart', expiry, snapshot)})
        except (OSError, RuntimeError):
            return 'Could not prepare confirmation right now. Nothing was cleared.', None
        count = len(items)
        word = 'item' if count == 1 else 'items'
        return (
            f'Clear all {count} {word} from your Swiggy cart?',
            {'inline_keyboard': [[{'text': 'Clear cart', 'callback_data': key}]]},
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
            uncertain='I could not confirm clearing your cart with Swiggy. Please check your cart before trying again.',
            reread_failed=(
                'I sent the clear request to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            ),
            format_cart_reply=format_clear,
        )

    def _find(self, query, address_id, snapshot):
        result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
        product = select_product(result)
        return product if product is not None else 'No available matching product found. Try another search.'
