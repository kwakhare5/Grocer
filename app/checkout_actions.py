"""Checkout review and 3-lock checkout gate (live ordering turned off by default)."""

import http.client
import secrets
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.checkout_rules import (
    DEFAULT_BUDGET_CAP_PAISE,
    CheckoutBlockedError,
    check_budget,
    compute_cart_fingerprint,
    format_paise,
    verify_checkout_bill,
)
from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    cap_telegram_text,
    format_amount,
    sanitize_display_text,
)
from app.shopping_session import (
    READ_ERRORS,
    ChoiceExpired,
    ReconnectRequired,
    rate_limit_message,
)

_READ_ERRORS = READ_ERRORS
_ACTIVE_ORDER_MESSAGE = (
    'You already have an order in progress or waiting for confirmation. '
    'Do not reorder until it is checked.'
)
_LOCK_UNAVAILABLE_MESSAGE = (
    'Could not verify checkout lock status right now. No order was placed.'
)
_UNCERTAIN_ORDER_MESSAGE = (
    'Could not confirm your order or payment outcome with Swiggy. '
    'Do not reorder — check the Swiggy app before trying again.'
)
_CONFIRMED_STATUSES = frozenset({'CONFIRMED', 'PLACED', 'ORDER_CONFIRMED', 'PAID', 'SUCCESS'})
_FAILED_STATUSES = frozenset({'FAILED', 'CANCELLED', 'EXPIRED', 'REJECTED', 'PAYMENT_FAILED'})


def _unwrap_checkout_payload(raw_result):
    if not isinstance(raw_result, dict) or raw_result.get('isError') is True:
        return None
    structured = raw_result.get('structuredContent')
    if isinstance(structured, dict):
        return structured
    content = raw_result.get('content')
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get('text')
        if isinstance(text, str):
            import json

            try:
                parsed = json.loads(text)
            except ValueError:
                return None
            if isinstance(parsed, dict):
                return parsed
    return None


def _extract_opaque_ref(payload, keys):
    if not isinstance(payload, dict):
        return None
    roots = [payload]
    if isinstance(payload.get('data'), dict):
        roots.append(payload['data'])
    for root in roots:
        for key in keys:
            raw = root.get(key)
            if isinstance(raw, str):
                cleaned = ''.join(ch for ch in raw if ord(ch) >= 32 and ord(ch) != 127).strip()
                if cleaned:
                    return cleaned[:128]
            if type(raw) is int and not isinstance(raw, bool):
                return str(raw)[:128]
    return None


def _extract_status_token(payload):
    if not isinstance(payload, dict):
        return None
    data = payload.get('data') if isinstance(payload.get('data'), dict) else None
    roots = [data, payload] if data is not None else [payload]

    inner_tokens = []
    for root in roots:
        for key in ('orderStatus', 'paymentStatus'):
            raw = root.get(key)
            if isinstance(raw, str) and raw.strip():
                inner_tokens.append(raw.strip().upper())
    if inner_tokens:
        for tok in inner_tokens:
            if tok in _FAILED_STATUSES:
                return tok
        for tok in inner_tokens:
            if tok not in _CONFIRMED_STATUSES:
                return tok
        return inner_tokens[0]

    for root in roots:
        for key in ('status', 'state'):
            raw = root.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip().upper()
    return None


def _mark_attempt(attempts, attempt_id, status, *, swiggy_order_id=None, paas_id=None):
    try:
        return bool(
            attempts.mark_status(
                attempt_id,
                status,
                swiggy_order_id=swiggy_order_id,
                paas_id=paas_id,
            )
        )
    except (psycopg.Error, OSError):
        return False
_DRIFT_MESSAGE = (
    'Your cart, price, or address changed. Nothing was ordered — please request a fresh checkout review.'
)
_DRY_RUN_PAYMENT_KEY = 'selected_when_enabled'
_DRY_RUN_PAYMENT_LABEL = 'Chosen at real checkout (no card/OTP)'


def _format_review_card(cart_env, bill, address_label, payment_label, cap_paise, *, live_enabled):
    data = cart_env.get('data') if isinstance(cart_env, dict) else {}
    lines = ['Checkout review:']
    for item in data.get('items', []):
        name = sanitize_display_text(item.get('itemName'), max_len=100, fallback='Item')
        variant = sanitize_display_text(item.get('itemVariant'), max_len=60)
        label = f'{name} ({variant})' if variant else name
        qty = item.get('quantity', 1)
        price = item.get('discountedFinalPrice')
        if type(price) in (int, float) and not isinstance(price, bool):
            lines.append(f'- {label} × {qty} — ₹{format_amount(price)}')
        else:
            lines.append(f'- {label} × {qty}')
    lines.append('')
    for label, value in bill.bill_lines:
        lines.append(f'{sanitize_display_text(label, max_len=80)}: {sanitize_display_text(value, max_len=64)}')
    lines.append(f'To Pay: {bill.to_pay_display}')
    lines.append('')
    lines.append(f'Delivery address: {sanitize_display_text(address_label, max_len=200)}')
    lines.append(f'Payment: {sanitize_display_text(payment_label, max_len=80)}')
    lines.append(f'Limit check: within {format_paise(cap_paise)} limit.')
    if not live_enabled:
        lines.append('Live ordering is turned off — tapping checks safety rules only and places no order.')
    return cap_telegram_text('\n'.join(lines))


def _collect_future(future):
    try:
        return future.result(), None
    except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, *_READ_ERRORS) as exc:
        return None, exc


def _parallel_pair(first_fn, second_fn):
    with ThreadPoolExecutor(max_workers=2) as pool:
        first_future = pool.submit(first_fn)
        second_future = pool.submit(second_fn)
        first_val, first_exc = _collect_future(first_future)
        second_val, second_exc = _collect_future(second_future)
    for exc_type in (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError):
        if isinstance(first_exc, exc_type):
            raise first_exc
        if isinstance(second_exc, exc_type):
            raise second_exc
    return first_val, first_exc, second_val, second_exc


class CheckoutActionsMixin:
    def _check_active_checkout_lock(self):
        attempts = self._checkout_attempts
        if attempts is None:
            return None
        try:
            active = attempts.get_active(self._store.allowed_user_id)
        except (psycopg.Error, OSError, ValueError):
            return _LOCK_UNAVAILABLE_MESSAGE
        if active is not None:
            return _ACTIVE_ORDER_MESSAGE
        return None

    def _invalidate_checkout_choices(self):
        with self._lock:
            stale_groups = {
                entry[0]
                for key, entry in self._cart_choices.items()
                if key.startswith('co_')
                or (isinstance(entry[1], tuple) and entry[1] and entry[1][0] == 'checkout_confirm')
            }
            if not stale_groups:
                return
            self._cart_choices = {
                key: entry for key, entry in self._cart_choices.items() if entry[0] not in stale_groups
            }
            for group_id in stale_groups:
                timer = self._cart_timers.pop(group_id, None)
                if timer is not None:
                    timer.cancel()

    def request_checkout(self):
        self._invalidate_checkout_choices()
        lock_msg = self._check_active_checkout_lock()
        if lock_msg is not None:
            return lock_msg, None
        try:
            addr_val, addr_exc, cart_val, cart_exc = _parallel_pair(
                lambda: self._get_addresses(with_snapshot=True, force=True),
                lambda: self._call('get_cart', {}, with_snapshot=True),
            )
            if addr_exc is not None:
                raise addr_exc
            addr_snap, addresses = addr_val
            choices = address_choices(addresses)
            if not choices:
                return 'Add a delivery address in Swiggy first.', None
            selected_id = self._resolve_address(addresses)
            if not selected_id:
                return (
                    'Choose a delivery address first — say "show my addresses" and pick one, '
                    'then try checkout again.'
                ), None
            if cart_exc is not None:
                raise cart_exc
            cart_snap, cart_env = cart_val
            if addr_snap != cart_snap:
                raise ChoiceExpired()
            snapshot = addr_snap
            label_by_id = dict(choices)
            address_label = label_by_id[selected_id]
            bill = verify_checkout_bill(cart_env)
        except ChoiceExpired:
            return 'Connection changed. Please try checkout again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except CheckoutBlockedError as exc:
            return str(exc), None
        except _READ_ERRORS:
            return 'Could not verify your cart and address for checkout right now. No order was placed.', None

        cap_paise = getattr(self, '_budget_cap_paise', DEFAULT_BUDGET_CAP_PAISE)
        allowed, budget_msg = check_budget(bill.to_pay_paise, cap_paise)
        if not allowed:
            return budget_msg, None

        payment_key = _DRY_RUN_PAYMENT_KEY
        payment_label = _DRY_RUN_PAYMENT_LABEL
        fingerprint = compute_cart_fingerprint(bill, selected_id, payment_key, snapshot)
        key = 'co_' + secrets.token_urlsafe(16)
        cancel_key = 'cx_' + secrets.token_urlsafe(16)
        expiry = time.monotonic() + 600
        try:
            self._store_cart_choices({
                key: ('checkout_confirm', expiry, selected_id, payment_key, fingerprint, bill.to_pay_paise, snapshot),
                cancel_key: ('cancel', expiry, 'Cancelled. No order was placed.'),
            })
        except (OSError, RuntimeError):
            return 'Could not prepare checkout confirmation right now. No order was placed.', None

        text = _format_review_card(
            cart_env,
            bill,
            address_label,
            payment_label,
            cap_paise,
            live_enabled=self._live_checkout_enabled,
        )
        return text, {'inline_keyboard': [[
            {'text': f'Place order ({bill.to_pay_display})'[:60], 'callback_data': key},
            {'text': 'Cancel', 'callback_data': cancel_key},
        ]]}

    def _apply_checkout(self, address_id, payment_key, expected_fingerprint, expected_paise, snapshot):
        # Lock 2a: ensure no active or unconfirmed order exists.
        lock_msg = self._check_active_checkout_lock()
        if lock_msg is not None:
            return lock_msg
        # Lock 2b: immediately re-read live addresses and cart and check fingerprint drift.
        try:
            addr_val, addr_exc, cart_val, cart_exc = _parallel_pair(
                lambda: self._get_addresses(expected_snapshot=snapshot, force=True),
                lambda: self._call('get_cart', {}, expected_snapshot=snapshot),
            )
            if addr_exc is not None:
                raise addr_exc
            choices = address_choices(addr_val)
            if address_id not in {choice[0] for choice in choices}:
                return _DRIFT_MESSAGE
            if cart_exc is not None:
                raise cart_exc
            bill = verify_checkout_bill(cart_val)
        except ChoiceExpired:
            return 'Connection changed. No order was placed — please request a fresh checkout review.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again. No order was placed.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except CheckoutBlockedError as exc:
            return str(exc) + ' No order was placed.'
        except _READ_ERRORS:
            return 'Could not re-verify your cart and address right now. No order was placed.'

        cap_paise = getattr(self, '_budget_cap_paise', DEFAULT_BUDGET_CAP_PAISE)
        allowed, budget_msg = check_budget(bill.to_pay_paise, cap_paise)
        if not allowed:
            return budget_msg

        current_fingerprint = compute_cart_fingerprint(bill, address_id, payment_key, snapshot)
        if current_fingerprint != expected_fingerprint or bill.to_pay_paise != expected_paise:
            return _DRIFT_MESSAGE

        # Lock 3: explicit enablement flag.
        if not self._live_checkout_enabled:
            return 'Live ordering is turned off. No order was placed.'

        return self._dispatch_live_checkout(address_id, payment_key, current_fingerprint, bill, snapshot)

    def _dispatch_live_checkout(self, address_id, payment_key, fingerprint, bill, snapshot):
        attempts = self._checkout_attempts
        if attempts is None:
            return 'Checkout lock storage is not configured. No order was placed.'
        try:
            attempt = attempts.acquire(self._store.allowed_user_id, fingerprint, bill.to_pay_paise)
        except (psycopg.Error, OSError, ValueError):
            return _LOCK_UNAVAILABLE_MESSAGE
        if attempt is None:
            return _ACTIVE_ORDER_MESSAGE

        dispatched = [False]

        def check_current():
            if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                raise ChoiceExpired('Connection changed')

        try:
            connection = self._load_active_connection(snapshot)
            args = {'addressId': address_id}
            if payment_key and payment_key != _DRY_RUN_PAYMENT_KEY:
                args['paymentMethod'] = payment_key
            client = InstamartClient(connection.access_token)
            raw_result = client.call_checkout_write(
                'checkout',
                args,
                live_checkout_enabled=self._live_checkout_enabled,
                before_dispatch=check_current,
                on_dispatch=lambda: dispatched.__setitem__(0, True),
            )
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, PermissionError, ValueError) as exc:
            if not dispatched[0]:
                if not _mark_attempt(attempts, attempt.attempt_id, 'failed'):
                    return _UNCERTAIN_ORDER_MESSAGE
                if isinstance(exc, ChoiceExpired):
                    return 'Connection changed. No order was placed.'
                if isinstance(exc, ReconnectRequired):
                    return 'Please sign in to Swiggy again. No order was placed.'
                if isinstance(exc, SwiggyRateLimitError):
                    return rate_limit_message(exc)
                return 'Live ordering is turned off. No order was placed.'
            _mark_attempt(attempts, attempt.attempt_id, 'uncertain')
            return _UNCERTAIN_ORDER_MESSAGE
        except (
            SwiggyToolError,
            SwiggyAuthError,
            HTTPError,
            URLError,
            http.client.HTTPException,
            OSError,
            TimeoutError,
            psycopg.Error,
            InvalidToken,
        ):
            final_status = 'uncertain' if dispatched[0] else 'failed'
            if not _mark_attempt(attempts, attempt.attempt_id, final_status):
                return _UNCERTAIN_ORDER_MESSAGE
            if final_status == 'failed':
                return 'Could not start checkout safely. No order was placed.'
            return _UNCERTAIN_ORDER_MESSAGE

        payload = _unwrap_checkout_payload(raw_result)
        order_ref = _extract_opaque_ref(payload, ('orderId', 'order_id'))
        paas_ref = _extract_opaque_ref(payload, ('paasId', 'paas_id'))
        status_token = _extract_status_token(payload)

        if status_token in _CONFIRMED_STATUSES:
            if not _mark_attempt(
                attempts, attempt.attempt_id, 'confirmed', swiggy_order_id=order_ref, paas_id=paas_ref,
            ):
                return _UNCERTAIN_ORDER_MESSAGE
            return f'Order confirmed on Swiggy for {bill.to_pay_display}.'
        if status_token in _FAILED_STATUSES:
            if not _mark_attempt(
                attempts, attempt.attempt_id, 'failed', swiggy_order_id=order_ref, paas_id=paas_ref,
            ):
                return _UNCERTAIN_ORDER_MESSAGE
            return 'Swiggy declined or cancelled checkout. No order was confirmed.'
        if not _mark_attempt(
            attempts, attempt.attempt_id, 'uncertain', swiggy_order_id=order_ref, paas_id=paas_ref,
        ):
            return _UNCERTAIN_ORDER_MESSAGE
        if paas_ref or order_ref:
            return (
                'Checkout was sent to Swiggy and is waiting for payment or confirmation. '
                'Do not reorder — check the Swiggy app.'
            )
        return _UNCERTAIN_ORDER_MESSAGE

    def _load_active_connection(self, snapshot):
        current = self._store.snapshot(self._store.allowed_user_id)
        if current is None:
            raise ReconnectRequired('Not connected')
        if current != snapshot:
            raise ChoiceExpired('Connection changed')
        connection = self._store.load_snapshot(self._store.allowed_user_id, snapshot)
        if connection.expires_at is None or connection.refresh_uncertain or connection.expires_at <= time.time() + 60:
            raise ReconnectRequired('Reconnect required')
        return connection

    def check_active_payment_status(self):
        attempts = self._checkout_attempts
        if attempts is None:
            return 'No checkout attempt storage is configured.'
        try:
            active = attempts.get_active(self._store.allowed_user_id)
        except (psycopg.Error, OSError, ValueError):
            return _LOCK_UNAVAILABLE_MESSAGE
        if active is None:
            return 'There is no pending order waiting for payment status.'
        if not active.paas_id:
            return _UNCERTAIN_ORDER_MESSAGE
        try:
            snapshot = self._store.snapshot(self._store.allowed_user_id)
            if snapshot is None:
                return 'Please sign in to Swiggy again.'
            connection = self._load_active_connection(snapshot)

            def check_current():
                if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                    raise ChoiceExpired('Connection changed')

            args = {'paasId': active.paas_id}
            if active.swiggy_order_id:
                args['orderId'] = active.swiggy_order_id
            raw_result = InstamartClient(connection.access_token).call_payment_status(
                args, before_dispatch=check_current,
            )
        except (ReconnectRequired, ChoiceExpired):
            return 'Please sign in to Swiggy again to check payment status.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except (
            SwiggyToolError,
            SwiggyAuthError,
            HTTPError,
            URLError,
            http.client.HTTPException,
            OSError,
            TimeoutError,
            psycopg.Error,
            InvalidToken,
            ValueError,
        ):
            return _UNCERTAIN_ORDER_MESSAGE

        payload = _unwrap_checkout_payload(raw_result)
        status_token = _extract_status_token(payload)
        order_ref = _extract_opaque_ref(payload, ('orderId', 'order_id'))
        if status_token in _CONFIRMED_STATUSES:
            if not _mark_attempt(attempts, active.attempt_id, 'confirmed', swiggy_order_id=order_ref):
                return _UNCERTAIN_ORDER_MESSAGE
            return 'Payment and order are confirmed on Swiggy.'
        if status_token in _FAILED_STATUSES:
            if not _mark_attempt(attempts, active.attempt_id, 'failed', swiggy_order_id=order_ref):
                return _UNCERTAIN_ORDER_MESSAGE
            return 'Payment failed or expired. You can start a fresh checkout review when ready.'
        return (
            'Payment is still pending or could not be confirmed yet. '
            'Do not reorder — check the Swiggy app.'
        )
