"""Single-user shopping coordinator; address and cart choices remain in memory."""

import http.client
import secrets
import threading
import time
from urllib.error import URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.cart_actions import CartActionsMixin
from app.checkout_actions import CheckoutActionsMixin
from app.checkout_rules import DEFAULT_BUDGET_CAP_PAISE
from app.conversation import MAX_MESSAGE_CHARS, match_shortcut
from app.instamart_client import SwiggyRateLimitError, clear_session_cache
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    format_cart,
    product_candidates,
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
_CHOICE_TTL_SECONDS = 600
_MAX_CHOICES = 100
_PAYMENT_STATUS_PHRASES = frozenset({'check payment status', 'payment status', '/payment_status'})
STARTER_KEYBOARD = {
    'inline_keyboard': [[
        {'text': '🛒 Cart', 'callback_data': 'nav_cart'},
        {'text': '📍 Addresses', 'callback_data': 'nav_addresses'},
        {'text': '📦 Orders', 'callback_data': 'nav_orders'},
    ]],
}


def _short_btn_label(idx, name, price=None, *, max_len=24):
    clean = ' '.join(name.split())
    if price is None:
        return f'{idx}. {clean[:max_len]}'
    suffix = f' · ₹{price:g}'
    avail = max(4, max_len - len(suffix) - len(f'{idx}. '))
    short = clean[:avail].rstrip()
    return f'{idx}. {short}{suffix}'


def _expired_hint(key):
    if isinstance(key, str):
        if key.startswith('cx_'):
            return 'That choice already closed. Nothing was changed.'
        if key.startswith('sa_'):
            return 'That choice expired. Send "address" to pick again.'
        if key.startswith('to_'):
            return 'That choice expired. Send "track" to check again.'
        if key.startswith('ro_'):
            return 'That choice expired. Send "reorder" to preview again.'
        if key.startswith('co_ps_'):
            return 'That button expired. Send "check payment status" to try again.'
        if key.startswith('co_'):
            return 'That review expired. Nothing was ordered — send "checkout" to refresh.'
        if key.startswith('sr_'):
            return 'That search choice expired. Please search again.'
        if key.startswith(('ca_', 'cr_', 'cc_', 'ct_')):
            return 'That choice expired. Nothing was changed — send "cart" to refresh.'
    return 'That choice expired. Nothing was changed — please try again.'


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
        self._cart_choices = {}
        self._cart_timers = {}
        self._active_address_id = None
        self._address_cache = None
        self._refresh_lock = threading.Lock()

    def _get_addresses(self, *, expected_snapshot=None, with_snapshot=False, force=False):
        prefetched = None
        if not force:
            current_snapshot = expected_snapshot
            if current_snapshot is None:
                current_snapshot = self._store.snapshot(self._store.allowed_user_id)
                if current_snapshot is None:
                    raise ReconnectRequired()
                prefetched = current_snapshot
            with self._lock:
                cached = self._address_cache
            if (cached is not None and current_snapshot is not None
                    and time.monotonic() < cached[0] and cached[1] == current_snapshot):
                return (cached[1], cached[2]) if with_snapshot else cached[2]
        extra = {'prefetched_snapshot': prefetched} if prefetched is not None else {}
        snapshot, addresses = self._call(
            'get_addresses', {}, expected_snapshot=expected_snapshot, with_snapshot=True, **extra,
        )
        with self._lock:
            self._address_cache = (time.monotonic() + ADDRESS_CACHE_SECONDS, snapshot, addresses)
        return (snapshot, addresses) if with_snapshot else addresses

    def reset_in_memory_state(self):
        with self._lock:
            self._choices = {}
            self._cart_timers = {}
            self._cart_choices = {}
            self._active_address_id = None
            self._address_cache = None
        clear_session_cache()

    def _prune_choices_locked(self, now):
        expired = [k for k, v in self._choices.items() if v[0] <= now]
        for k in expired:
            self._choices.pop(k, None)

    def _prune_cart_choices_locked(self, now):
        expired_groups = {
            v[0] for v in self._cart_choices.values()
            if isinstance(v[1], tuple) and len(v[1]) >= 2 and v[1][1] <= now
        }
        if expired_groups:
            self._cart_choices = {
                k: v for k, v in self._cart_choices.items() if v[0] not in expired_groups
            }

    def _drop_cart_groups(self, group_ids):
        if not group_ids:
            return
        drop = set(group_ids)
        with self._lock:
            self._cart_choices = {
                k: v for k, v in self._cart_choices.items() if v[0] not in drop
            }

    def _store_cart_choices(self, entries):
        group_id = secrets.token_urlsafe(8)
        now = time.monotonic()
        with self._lock:
            self._prune_cart_choices_locked(now)
            for key, payload in entries.items():
                self._cart_choices[key] = (group_id, payload)
            while len(self._cart_choices) > _MAX_CHOICES:
                oldest_key = next(iter(self._cart_choices))
                oldest_group = self._cart_choices[oldest_key][0]
                if oldest_group == group_id:
                    self._cart_choices.pop(oldest_key, None)
                else:
                    self._cart_choices = {
                        k: v for k, v in self._cart_choices.items() if v[0] != oldest_group
                    }
        return group_id

    def _active_payment_status_keyboard(self):
        attempts = self._checkout_attempts
        if attempts is None:
            return None
        try:
            active = attempts.get_active(self._store.allowed_user_id)
        except (psycopg.Error, OSError, ValueError):
            return None
        if active is None or not active.paas_id:
            return None
        key = 'co_ps_' + secrets.token_urlsafe(12)
        expiry = time.monotonic() + _CHOICE_TTL_SECONDS
        try:
            self._store_cart_choices({key: ('check_payment_status', expiry)})
        except (OSError, RuntimeError):
            return None
        return {'inline_keyboard': [[{'text': 'Check payment status', 'callback_data': key}]]}

    def _handle_checkout_request(self):
        text, keyboard = self.request_checkout()
        if keyboard is None and 'waiting for confirmation' in text.lower():
            keyboard = self._active_payment_status_keyboard()
        return text, keyboard

    def search(self, text):
        raw = text.strip()
        if not raw or len(raw) > MAX_MESSAGE_CHARS:
            return 'Please send a product name.', None
        if raw.lower().rstrip('?!.').strip() in _PAYMENT_STATUS_PHRASES:
            return self.check_active_payment_status(), None
        outcome = None
        if raw.startswith('/'):
            outcome = match_shortcut(raw)
            if outcome is None:
                return 'Please send a product name.', None
        elif self._interpreter is not None:
            outcome = self._interpreter.interpret(raw)
        if outcome is not None:
            if outcome.kind == 'cart_lookup':
                return self.cart_view()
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
                return self._handle_checkout_request()
            if outcome.kind == 'rate_limited':
                return 'AI is busy right now. Please try again in a minute.', None
            if outcome.kind == 'support_handoff':
                return (
                    'Swiggy does not handle support, refunds, or cancellations here. '
                    'Open Help / Support in the Swiggy app.'
                ), None
            if outcome.kind == 'clarify':
                return outcome.prompt or 'Which product would you like me to look up?', None
            if outcome.kind == 'write_blocked':
                return (
                    'That is turned off here. Live orders, spending limit overrides, and address edits are blocked.\n'
                    'Use a quick button below or send a product name.'
                ), STARTER_KEYBOARD
            if outcome.kind == 'not_yet_supported':
                return (
                    'That feature is not supported yet.\n'
                    'Use a quick button below or ask for a product.'
                ), STARTER_KEYBOARD
            if outcome.kind == 'chat_help':
                return (
                    'Hi! Ask for any product, or tap a quick button below.'
                ), STARTER_KEYBOARD
            if outcome.kind == 'privacy_blocked':
                return 'Please remove phone numbers or email addresses before sending your message.', None
            if outcome.kind != 'search' or not outcome.query:
                return 'Could not understand that right now. Please try again in a moment.', None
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
                return self._find_with_buttons(query, selected, snapshot, prefetched_snapshot=snapshot)
            now = time.monotonic()
            with self._lock:
                self._choices = {}
                buttons = []
                for address_id, label in choices[:_MAX_CHOICES]:
                    key = 'a_' + secrets.token_urlsafe(16)
                    self._choices[key] = (now + _CHOICE_TTL_SECONDS, query, address_id, snapshot)
                    buttons.append([{'text': label[:60], 'callback_data': key}])
            return 'Choose a delivery address:', {'inline_keyboard': buttons}
        except ChoiceExpired:
            return 'Connection changed. Please search again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except (SwiggyToolError, URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError):
            return 'Could not search Swiggy. Check your connection and try again.', None

    def choose(self, key):
        now = time.monotonic()
        with self._lock:
            self._prune_choices_locked(now)
            choice = self._choices.get(key)
            if choice is None:
                return 'That choice expired. Please search again.'
            self._choices = {}
        try:
            text, _keyboard = self._find_with_buttons(choice[1], choice[2], choice[3])
            return text
        except ChoiceExpired:
            return 'That choice expired. Please search again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except (SwiggyToolError, URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError):
            return 'Could not search Swiggy. Check your connection and try again.'

    def choose_cart_action(self, key):
        now = time.monotonic()
        with self._lock:
            self._prune_cart_choices_locked(now)
            stored = self._cart_choices.get(key)
            if stored is None:
                return _expired_hint(key), None
            group_id, choice = stored
            self._cart_choices = {
                k: v for k, v in self._cart_choices.items() if v[0] != group_id
            }
        kind = choice[0]
        if kind == 'add_address':
            _, _, query, qty, address_id, snapshot = choice
            return self._resolve_and_add(query, qty, address_id, snapshot)
        if kind == 'add_many_address':
            _, _, items, address_id, snapshot = choice
            return self._resolve_and_add_many(items, address_id, snapshot)
        if kind == 'add_many_confirmed':
            _, _, ready_items, address_id, snapshot = choice
            return self._apply_add_many_confirmed(ready_items, address_id, snapshot)
        if kind == 'add_item':
            _, _, candidate, qty, address_id, snapshot = choice
            return self._apply_add(candidate, qty, address_id, snapshot)
        if kind == 'add_item_confirmed':
            _, _, candidate, qty, address_id, snapshot = choice
            return self._apply_add(candidate, qty, address_id, snapshot, confirmed=True)
        if kind == 'more_options':
            _, _, alts, address_id, snapshot = choice
            return self._show_more_options(alts, address_id, snapshot)
        if kind == 'cart_inc':
            _, _, candidate, snapshot = choice
            with self._lock:
                current_address_id = self._active_address_id
            return self._apply_add(candidate, 1, current_address_id, snapshot)
        if kind == 'cart_dec':
            _, _, spin_id, snapshot = choice
            return self._apply_remove(spin_id, 1, snapshot)
        if kind == 'cart_del':
            _, _, spin_id, snapshot = choice
            return self._apply_remove(spin_id, None, snapshot)
        if kind == 'cart_checkout':
            return self._handle_checkout_request()
        if kind == 'cart_clear_req':
            return self.request_clear()
        if kind == 'cancel':
            return choice[2], None
        if kind == 'remove_item':
            _, _, spin_id, qty, snapshot = choice
            return self._apply_remove(spin_id, qty, snapshot)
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
            text = self._apply_checkout(addr_id, payment_key, fingerprint, expected_paise, snapshot)
            keyboard = (
                self._active_payment_status_keyboard()
                if ('waiting for payment' in text.lower() or 'do not reorder' in text.lower() or 'waiting for confirmation' in text.lower())
                else None
            )
            return text, keyboard
        if kind == 'check_payment_status':
            return self.check_active_payment_status(), None
        return 'That choice expired. Nothing was changed — please try again.', None

    def cart_view(self):
        try:
            snapshot, result = self._call('get_cart', {}, with_snapshot=True)
            text = format_cart(result)
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except (ChoiceExpired, SwiggyToolError, URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return 'Could not read your cart right now. Please try again.', None
        return self._attach_cart_controls(text, result, snapshot)

    def _attach_cart_controls(self, text, cart_env, snapshot):
        data = cart_env.get('data') if isinstance(cart_env, dict) and cart_env.get('success') is True else None
        items = data.get('items') if isinstance(data, dict) else None
        if not isinstance(items, list) or not items:
            return text, None
        expiry = time.monotonic() + _CHOICE_TTL_SECONDS
        entries = {}
        rows = []
        if len(items) <= 3:
            for item in items:
                if not isinstance(item, dict):
                    continue
                spin_id = item.get('spinId')
                if not isinstance(spin_id, str) or not spin_id.strip():
                    continue
                name = item.get('itemName') if isinstance(item.get('itemName'), str) else 'Item'
                short = ' '.join(name.split())[:10].rstrip()
                sku_id = item.get('skuId') if isinstance(item.get('skuId'), str) and item.get('skuId').strip() else None
                raw_max = item.get('maxQuantity')
                max_q = raw_max if type(raw_max) is int and raw_max >= 1 else None
                from app.instamart_results import CartCandidate

                cand = CartCandidate(
                    spin_id=spin_id.strip(),
                    sku_id=sku_id,
                    name=name.strip(),
                    pack=item.get('itemVariant').strip() if isinstance(item.get('itemVariant'), str) else '',
                    price=item.get('discountedFinalPrice') if type(item.get('discountedFinalPrice')) in (int, float) else 0,
                    max_quantity=max_q,
                )
                k_dec = 'ct_' + secrets.token_urlsafe(12)
                k_inc = 'ct_' + secrets.token_urlsafe(12)
                k_del = 'ct_' + secrets.token_urlsafe(12)
                entries[k_dec] = ('cart_dec', expiry, cand.spin_id, snapshot)
                entries[k_inc] = ('cart_inc', expiry, cand, snapshot)
                entries[k_del] = ('cart_del', expiry, cand.spin_id, snapshot)
                rows.append([
                    {'text': f'−1 {short}', 'callback_data': k_dec},
                    {'text': f'+1 {short}', 'callback_data': k_inc},
                    {'text': 'Remove', 'callback_data': k_del},
                ])
        else:
            text = text + "\n\nSend 'remove <item>' to edit an item."
        k_co = 'ct_' + secrets.token_urlsafe(12)
        k_cl = 'ct_' + secrets.token_urlsafe(12)
        entries[k_co] = ('cart_checkout', expiry, snapshot)
        entries[k_cl] = ('cart_clear_req', expiry, snapshot)
        rows.append([
            {'text': 'Review checkout', 'callback_data': k_co},
            {'text': 'Clear cart', 'callback_data': k_cl},
        ])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return text, None
        return text, {'inline_keyboard': rows}

    def _show_more_options(self, alts, address_id, snapshot):
        expiry = time.monotonic() + 600
        lines = ['Other options:']
        entries = {}
        buttons = []
        for idx, cand in enumerate(alts[:3], start=1):
            lines.append(f'{idx}. {cand.name} ({cand.pack}) — ₹{cand.price:g}')
            key = 'ca_' + secrets.token_urlsafe(14)
            entries[key] = ('add_item', expiry, cand, 1, address_id, snapshot)
            buttons.append([{'text': f'Add {_short_btn_label(idx, cand.name, cand.price)}', 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare options right now. Please search again.', None
        return '\n'.join(lines), {'inline_keyboard': buttons}

    def _find_with_buttons(self, query, address_id, snapshot, *, prefetched_snapshot=None):
        extra = {'prefetched_snapshot': prefetched_snapshot} if prefetched_snapshot is not None else {}
        result = self._call(
            'search_products',
            {'query': query, 'addressId': address_id},
            expected_snapshot=snapshot,
            **extra,
        )
        candidates = product_candidates(result, limit=4, query=query)
        if not candidates:
            fallback = select_product(result)
            if fallback is not None:
                return fallback, None
            return 'No available matching product found. Try another search.', None
        best = candidates[0]
        text = f'{best.name} — {best.pack} — ₹{best.price:g}'
        expiry = time.monotonic() + 600
        entries = {}
        k_add = 'sr_' + secrets.token_urlsafe(12)
        entries[k_add] = ('add_item', expiry, best, 1, address_id, snapshot)
        row = [{'text': 'Add 1', 'callback_data': k_add}]
        if len(candidates) > 1:
            k_more = 'sr_' + secrets.token_urlsafe(12)
            entries[k_more] = ('more_options', expiry, tuple(candidates[1:4]), address_id, snapshot)
            row.append({'text': 'More options', 'callback_data': k_more})
        row.append({'text': '🛒 Cart', 'callback_data': 'nav_cart'})
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return text, None
        return text, {'inline_keyboard': [row]}
