"""Single-user shopping coordinator; address and cart choices remain in memory."""

import secrets
import threading
import time
from urllib.error import URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.cart_actions import CartActionsMixin
from app.checkout_actions import CheckoutActionsMixin
from app.checkout_rules import DEFAULT_BUDGET_CAP_PAISE
from app.instamart_client import SwiggyRateLimitError, clear_session_cache
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    format_cart,
    select_product,
)
from app.more_actions import MoreActionsMixin
from app.shopping_session import (
    ChoiceExpired,
    ReconnectRequired,
    ShoppingSessionMixin,
    rate_limit_message,
)

__all__ = ['ChoiceExpired', 'ReconnectRequired', 'Shopping']


ADDRESS_CACHE_SECONDS = 300


class Shopping(ShoppingSessionMixin, CartActionsMixin, MoreActionsMixin, CheckoutActionsMixin):
    def __init__(
        self,
        store,
        *,
        interpreter=None,
        checkout_attempts=None,
        budget_cap_paise=DEFAULT_BUDGET_CAP_PAISE,
        live_checkout_enabled=False,
    ):
        self._store = store
        self._interpreter = interpreter
        self._checkout_attempts = checkout_attempts
        self._budget_cap_paise = budget_cap_paise
        self._live_checkout_enabled = live_checkout_enabled is True
        self._lock = threading.Lock()
        self._choices = {}
        self._timer = None
        self._cart_choices = {}
        self._cart_timers = {}
        self._active_address_id = None
        self._address_cache = None
        self._refresh_lock = threading.Lock()

    def _get_addresses(self, *, expected_snapshot=None, with_snapshot=False, force=False):
        if not force:
            current_snapshot = expected_snapshot
            if current_snapshot is None:
                current_snapshot = self._store.snapshot(self._store.allowed_user_id)
            with self._lock:
                cached = self._address_cache
            if (cached is not None and current_snapshot is not None
                    and time.monotonic() < cached[0] and cached[1] == current_snapshot):
                return (cached[1], cached[2]) if with_snapshot else cached[2]
        snapshot, addresses = self._call('get_addresses', {}, expected_snapshot=expected_snapshot, with_snapshot=True)
        with self._lock:
            self._address_cache = (time.monotonic() + ADDRESS_CACHE_SECONDS, snapshot, addresses)
        return (snapshot, addresses) if with_snapshot else addresses

    def reset_in_memory_state(self):
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._choices = {}
            for timer in self._cart_timers.values():
                timer.cancel()
            self._cart_timers = {}
            self._cart_choices = {}
            self._active_address_id = None
            self._address_cache = None
        clear_session_cache()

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
            if outcome.kind == 'address_list':
                return self.list_addresses()
            if outcome.kind == 'order_history':
                return self.order_history(), None
            if outcome.kind == 'order_track':
                return self.track_active_order()
            if outcome.kind == 'reorder_preview':
                return self.reorder_preview()
            if outcome.kind == 'checkout_request':
                return self.request_checkout()
            if outcome.kind == 'support_handoff':
                return (
                    'Swiggy does not provide customer support, refund, or order cancellation tools here. '
                    'Please open Help / Support in the Swiggy app for assistance with an order.'
                ), None
            if outcome.kind == 'clarify':
                return outcome.prompt or 'Which product would you like me to look up?', None
            if outcome.kind == 'write_blocked':
                return (
                    'Live orders, payments, budget overrides, and address edits are not enabled here. '
                    'I can look up products, check your cart and bill, add or remove up to 3 items, '
                    'clear your cart with confirmation, switch your active address, show past orders, '
                    'track active deliveries, preview reorders, and show a dry-run checkout review.'
                ), None
            if outcome.kind == 'not_yet_supported':
                return (
                    'That feature is not supported yet. '
                    'I can look up products, check your cart and bill, add or remove up to 3 items, '
                    'clear your cart with confirmation, switch your active address, show past orders, '
                    'track active deliveries, preview reorders, and show a dry-run checkout review.'
                ), None
            if outcome.kind == 'chat_help':
                return (
                    'Hi! Ask me to look up a product, check your cart and bill, add or remove up to 3 items, '
                    'clear your cart, switch your active address, view past orders, track a delivery, '
                    'preview a reorder, or review checkout (live ordering stays off for now).'
                ), None
            if outcome.kind == 'privacy_blocked':
                return 'Please remove phone numbers or email addresses before sending your message.', None
            if outcome.kind != 'search' or not outcome.query:
                return 'I could not understand that right now. Please try again in a moment.', None
            query = outcome.query
        else:
            query = raw
        try:
            snapshot, addresses = self._get_addresses(with_snapshot=True)
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected = self._resolve_address(addresses)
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
            return rate_limit_message(exc), None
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
            return rate_limit_message(exc)
        except (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not search Swiggy. Check your connection and try again.'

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
        if kind == 'select_address':
            _, _, address_id, label, snapshot = choice
            return self._select_active_address(address_id, label, snapshot), None
        if kind == 'track_order':
            _, _, target_order_id, addr_id, snapshot = choice
            return self._fetch_delivery_status(target_order_id, addr_id, snapshot), None
        if kind == 'reorder_confirm':
            _, _, ready_items, addr_id, snapshot = choice
            return self._apply_reorder(ready_items, addr_id, snapshot), None
        if kind == 'checkout_confirm':
            _, _, addr_id, payment_key, fingerprint, expected_paise, snapshot = choice
            return self._apply_checkout(addr_id, payment_key, fingerprint, expected_paise, snapshot), None
        return 'That choice expired. Nothing was changed — please try again.', None

    def cart(self):
        try:
            result = self._call('get_cart', {})
            return format_cart(result)
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except (ChoiceExpired, SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart right now. Please try again.'

    def _find(self, query, address_id, snapshot):
        result = self._call('search_products', {'query': query, 'addressId': address_id}, expected_snapshot=snapshot)
        product = select_product(result)
        return product if product is not None else 'No available matching product found. Try another search.'
