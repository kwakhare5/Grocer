"""Read-only single-user shopping flow; address choices remain in memory."""

import secrets
import threading
import time
from dataclasses import replace
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.conversation import MAX_QUANTITY
from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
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
        self._cart_timer = None
        self._refresh_lock = threading.Lock()

    def _clear(self, generation):
        with self._lock:
            if self._timer is generation:
                self._choices = {}
                self._timer = None

    def _clear_cart_choices(self, generation):
        with self._lock:
            if self._cart_timer is generation:
                self._cart_choices = {}
                self._cart_timer = None

    def _store_cart_choices(self, entries):
        with self._lock:
            if self._cart_timer is not None:
                self._cart_timer.cancel()
            self._cart_choices = dict(entries)
            timer = threading.Timer(600, lambda: self._clear_cart_choices(timer))
            timer.daemon = True
            self._cart_timer = timer
            try:
                timer.start()
            except (OSError, RuntimeError):
                self._cart_choices = {}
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
                return self.add(outcome.query, outcome.quantity or 1)
            if outcome.kind == 'cart_remove':
                return self.remove(outcome.query, outcome.quantity)
            if outcome.kind == 'cart_clear':
                return self.request_clear()
            if outcome.kind == 'clarify':
                return outcome.prompt or 'Which product would you like me to look up?', None
            if outcome.kind == 'write_blocked':
                return (
                    'Orders, checkout, reorders, and account changes are not enabled yet. '
                    'I can look up products, check your cart and bill, add or remove one item, '
                    'and clear your cart with confirmation.'
                ), None
            if outcome.kind == 'not_yet_supported':
                return (
                    'I cannot check your orders, tracking, or support yet. '
                    'I can look up products, check your cart and bill, add or remove one item, '
                    'and clear your cart with confirmation.'
                ), None
            if outcome.kind == 'chat_help':
                return (
                    'Hi! Ask me to look up a grocery item, check your cart and bill, '
                    'add or remove one item, or clear your cart.'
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

    def choose_cart_action(self, key):
        with self._lock:
            choice = self._cart_choices.get(key)
            if choice is None:
                return 'That choice expired. Nothing was changed — please try again.', None
            self._cart_choices = {}
            if self._cart_timer is not None:
                self._cart_timer.cancel()
                self._cart_timer = None
        if time.monotonic() >= choice[1]:
            return 'That choice expired. Nothing was changed — please try again.', None
        kind = choice[0]
        if kind == 'add_address':
            _, _, query, qty, address_id, snapshot = choice
            return self._resolve_and_add(query, qty, address_id, snapshot)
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
            entry = {'spinId': item['spinId'], 'quantity': item['quantity']}
            if item['skuId'] is not None:
                entry['skuId'] = item['skuId']
            if item['spinId'] == candidate.spin_id:
                found = True
                new_qty = item['quantity'] + qty
                max_q = candidate.max_quantity or item['maxQuantity']
                if max_q is not None and new_qty > max_q:
                    return (
                        f'Cannot add {qty} more — Swiggy allows at most {max_q} '
                        f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                    )
                entry['quantity'] = new_qty
            payload_items.append(entry)
        if not found:
            if candidate.max_quantity is not None and qty > candidate.max_quantity:
                return (
                    f'Cannot add {qty} — Swiggy allows at most {candidate.max_quantity} '
                    f'of {candidate.name} ({candidate.pack}). Nothing was changed.'
                )
            new_entry = {'spinId': candidate.spin_id, 'quantity': qty}
            if candidate.sku_id is not None:
                new_entry['skuId'] = candidate.sku_id
            payload_items.append(new_entry)

        args = {'items': payload_items}
        if isinstance(address_id, str) and address_id:
            args['selectedAddressId'] = address_id

        dispatched = False

        def mark_dispatched():
            nonlocal dispatched
            dispatched = True

        try:
            self._write_call('update_cart', args, expected_snapshot=snapshot, on_dispatch=mark_dispatched)
        except ChoiceExpired:
            if not dispatched:
                return 'Connection changed. Nothing was added — please try again.'
            return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'
        except ReconnectRequired:
            if not dispatched:
                return 'Please sign in to Swiggy again. Nothing was added.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except SwiggyRateLimitError as exc:
            if not dispatched:
                return _rate_limit_message(exc)
            return _rate_limit_message(exc) + ' Check your cart before trying again.'
        except (SwiggyAuthError, HTTPError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (401, 403):
                return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'

        try:
            after_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            cart_text = format_cart(after_env)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, SwiggyToolError,
                URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return (
                'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            )
        return f'Added {candidate.name} ({candidate.pack}) × {qty}.\n\n{cart_text}'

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
                new_qty = item['quantity'] - qty
                entry = {'spinId': item['spinId'], 'quantity': new_qty}
                if item['skuId'] is not None:
                    entry['skuId'] = item['skuId']
                payload_items.append(entry)
            else:
                entry = {'spinId': item['spinId'], 'quantity': item['quantity']}
                if item['skuId'] is not None:
                    entry['skuId'] = item['skuId']
                payload_items.append(entry)

        if removed_label is None:
            return 'That item is no longer in your cart. Nothing was changed.'

        dispatched = False

        def mark_dispatched():
            nonlocal dispatched
            dispatched = True

        try:
            self._write_call('update_cart', {'items': payload_items}, expected_snapshot=snapshot, on_dispatch=mark_dispatched)
        except ChoiceExpired:
            if not dispatched:
                return 'Connection changed. Nothing was removed — please try again.'
            return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'
        except ReconnectRequired:
            if not dispatched:
                return 'Please sign in to Swiggy again. Nothing was removed.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except SwiggyRateLimitError as exc:
            if not dispatched:
                return _rate_limit_message(exc)
            return _rate_limit_message(exc) + ' Check your cart before trying again.'
        except (SwiggyAuthError, HTTPError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (401, 403):
                return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'I could not confirm that cart update with Swiggy. Please check your cart before trying again.'

        try:
            after_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            cart_text = format_cart(after_env)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, SwiggyToolError,
                URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return (
                'I sent the update to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            )
        return f'Removed {removed_label} × {removed_qty}.\n\n{cart_text}'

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
        dispatched = False

        def mark_dispatched():
            nonlocal dispatched
            dispatched = True

        try:
            self._write_call('clear_cart', {}, expected_snapshot=snapshot, on_dispatch=mark_dispatched)
        except ChoiceExpired:
            if not dispatched:
                return 'Connection changed. Your cart was not cleared — please try again.'
            return 'I could not confirm clearing your cart with Swiggy. Please check your cart before trying again.'
        except ReconnectRequired:
            if not dispatched:
                return 'Please sign in to Swiggy again. Your cart was not cleared.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except SwiggyRateLimitError as exc:
            if not dispatched:
                return _rate_limit_message(exc)
            return _rate_limit_message(exc) + ' Check your cart before trying again.'
        except (SwiggyAuthError, HTTPError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (401, 403):
                return 'I could not confirm clearing your cart with Swiggy. Please check your cart before trying again.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'I could not confirm clearing your cart with Swiggy. Please check your cart before trying again.'

        try:
            after_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            cart_text = format_cart(after_env)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, SwiggyToolError,
                URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return (
                'I sent the clear request to Swiggy, but could not re-read your cart to confirm it. '
                'Please check your cart before trying again.'
            )
        if cart_text == 'Your Swiggy cart is empty.':
            return f'Cart cleared.\n\n{cart_text}'
        return f'I asked Swiggy to clear your cart, but it is not empty yet:\n\n{cart_text}'

    def _find(self, query, address_id, snapshot):
        result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
        product = select_product(result)
        return product if product is not None else 'No available matching product found. Try another search.'
