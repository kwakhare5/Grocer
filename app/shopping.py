"""Read-only single-user shopping flow; address choices remain in memory."""

import secrets
import threading
import time
from dataclasses import replace
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    format_cart,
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
        self._refresh_lock = threading.Lock()

    def _clear(self, generation):
        with self._lock:
            if self._timer is generation:
                self._choices = {}
                self._timer = None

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

    def search(self, text):
        raw = text.strip()
        if not raw or len(raw) > 200 or raw.startswith('/'):
            return 'Please send a product name.', None
        if self._interpreter is not None:
            outcome = self._interpreter.interpret(raw)
            if outcome.kind == 'cart_lookup':
                return self.cart(), None
            if outcome.kind == 'clarify':
                return outcome.prompt or 'Which product would you like me to look up?', None
            if outcome.kind == 'write_blocked':
                return 'Cart and order changes are not enabled yet. I can look up products and check your cart right now.', None
            if outcome.kind == 'not_yet_supported':
                return 'I cannot check your orders, tracking, or support yet. I can look up products and check your cart right now.', None
            if outcome.kind == 'chat_help':
                return 'Hi! Ask me about a grocery item on Swiggy Instamart, or ask to see your cart and bill.', None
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

    def _find(self, query, address_id, snapshot):
        result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
        product = select_product(result)
        return product if product is not None else 'No available matching product found. Try another search.'
