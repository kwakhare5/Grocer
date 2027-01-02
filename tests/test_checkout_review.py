import copy
import io
import json
import time
from pathlib import Path
from secrets import randbits

import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.checkout_attempts import CheckoutAttempts
from app.connections import ConfirmedConnections, PendingConnection, PendingConnections
from app.conversation import Interpretation, parse_interpretation
from app.telegram_webhook import create_app

_MIGRATION = Path(__file__).resolve().parent.parent / 'migrations' / '003_checkout_attempts.sql'


class _FixedInterpreter:
    def __init__(self, kind, **kwargs):
        self._outcome = Interpretation(kind, **kwargs)

    def interpret(self, _text):
        return self._outcome


def _cart_payload(*, to_pay='₹249.00', total='249.00', price=240, in_stock=True, qty=1, fee_value='₹9'):
    return {'structuredContent': {
        'items': [{
            'spinId': 'spin-1',
            'skuId': 'sku-1',
            'itemName': 'Amul Taaza',
            'itemVariant': '1 L',
            'quantity': qty,
            'isInStockAndAvailable': in_stock,
            'discountedFinalPrice': price,
        }],
        'billBreakdown': {
            'lineItems': [
                {'label': 'Item Total', 'value': f'₹{price}'},
                {'label': 'Handling Fee', 'value': fee_value},
                {'label': 'Delivery Partner Fee', 'value': 'FREE'},
            ],
            'toPay': {'label': 'To Pay', 'value': to_pay},
        },
        'cartTotalAmount': total,
    }}


def _addr_payload(addr_id='addr-1', label='Home, Indiranagar', *, default_id='addr-1'):
    return {'structuredContent': {
        'addresses': [{'id': addr_id, 'addressLine': label, 'phoneNumber': '9876543210'}],
        'pagination': {'total': 1, 'hasMore': False},
        'resolution': {'defaultAddressId': default_id},
    }}


def _setup_webhook(local_test_dsn, *, interpreter, with_attempts=True):
    user_id = randbits(31) + 1
    key = Fernet.generate_key()
    store = ConfirmedConnections(local_test_dsn, key, user_id)
    store.save(
        user_id,
        PendingConnection(
            access_token='tok-checkout-review',
            refresh_token='ref-checkout-review',
            expires_at=int(time.time()) + 3600,
        ),
    )
    attempts = None
    if with_attempts:
        sql = _MIGRATION.read_text(encoding='utf-8')
        with psycopg.connect(local_test_dsn) as conn:
            if conn.execute("SELECT to_regclass('public.grocer_checkout_attempts')").fetchone()[0] is None:
                conn.execute(sql)
                conn.commit()
        attempts = CheckoutAttempts(local_test_dsn)
    pending = PendingConnections(user_id)
    app = create_app(
        'test-secret',
        pending,
        store,
        interpreter=interpreter,
        checkout_attempts=attempts,
        live_checkout_enabled=False,
    )
    return TestClient(app), user_id, store, attempts


def _install_fake_swiggy(monkeypatch, state):
    calls = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': n} for n in ('get_addresses', 'get_cart', 'checkout', 'confirm_order')]}
        elif method == 'tools/call':
            name = payload['params']['name']
            calls.append(name)
            if name == 'get_addresses':
                result = state['addresses']
            elif name == 'get_cart':
                result = state['cart']
            else:
                raise AssertionError(f'Money/write tool must never be called in dry-run: {name}')
        else:
            raise AssertionError(f'Unexpected method: {method}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'))

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def _send_text(client, user_id, text):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'},
        json={
            'update_id': randbits(62),
            'message': {'from': {'id': user_id}, 'chat': {'id': user_id, 'type': 'private'}, 'text': text},
        },
    ).json()


def _tap(client, user_id, callback_data, *, sender_id=None):
    actor = user_id if sender_id is None else sender_id
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'test-secret'},
        json={
            'update_id': randbits(62),
            'callback_query': {
                'id': 'cb-' + str(randbits(32)),
                'from': {'id': actor},
                'message': {'chat': {'id': actor, 'type': 'private'}},
                'data': callback_data,
            },
        },
    ).json()


def test_parse_interpretation_accepts_checkout_request_only_without_extras():
    valid = json.dumps({'intent': 'checkout_request', 'query': None, 'quantity': None, 'prompt': None, 'items': None})
    assert parse_interpretation(valid) == Interpretation('checkout_request')
    invalid = json.dumps({'intent': 'checkout_request', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None})
    assert parse_interpretation(invalid).kind == 'provider_error'


def test_checkout_review_happy_path_and_dry_run_lock3(local_test_dsn, monkeypatch):
    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    state = {'addresses': _addr_payload(), 'cart': _cart_payload()}
    calls = _install_fake_swiggy(monkeypatch, state)

    review = _send_text(client, user_id, 'checkout')
    assert '🧾 <b>Checkout review:</b>' in review['text']
    assert '₹249' in review['text']
    assert 'Home, Indiranagar' in review['text']
    assert '9876543210' not in review['text']
    button = review['reply_markup']['inline_keyboard'][0][0]
    assert button['callback_data'].startswith('co_')
    assert 'Place order' in button['text']

    # Wrong sender tap is ignored silently and leaves the real button usable.
    _tap(client, user_id, button['callback_data'], sender_id=user_id + 999)

    # Valid tap passes Locks 1-2, stops at Lock 3.
    confirm = _tap(client, user_id, button['callback_data'])
    assert confirm['text'] == 'Live ordering is turned off. No order was placed.'

    # Replaying the one-use button fails safely.
    replay = _tap(client, user_id, button['callback_data'])
    assert 'expired' in replay['text'].lower()
    assert 'checkout' not in calls
    assert 'confirm_order' not in calls


def test_checkout_review_detects_price_and_address_drift(local_test_dsn, monkeypatch):
    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    state = {'addresses': _addr_payload(), 'cart': _cart_payload()}
    calls = _install_fake_swiggy(monkeypatch, state)

    review = _send_text(client, user_id, 'place my order')
    token = review['reply_markup']['inline_keyboard'][0][0]['callback_data']

    # Drift: cart total increases by ₹10 before user taps.
    drifted = copy.deepcopy(state['cart'])
    drifted['structuredContent']['billBreakdown']['toPay']['value'] = '₹259.00'
    drifted['structuredContent']['cartTotalAmount'] = '259.00'
    state['cart'] = drifted

    reply = _tap(client, user_id, token)
    assert 'changed' in reply['text'].lower()
    assert 'Nothing was ordered' in reply['text']
    assert 'checkout' not in calls

    # Drift: address changed before tap.
    review_2 = _send_text(client, user_id, 'place my order')
    token_2 = review_2['reply_markup']['inline_keyboard'][0][0]['callback_data']
    state['addresses'] = _addr_payload(addr_id='addr-2', label='Office', default_id='addr-2')
    reply_2 = _tap(client, user_id, token_2)
    assert 'changed' in reply_2['text'].lower()
    assert 'Nothing was ordered' in reply_2['text']


@pytest.mark.parametrize(('cart_override', 'expected_substring'), [
    ({'structuredContent': {'items': []}}, 'empty'),
    (_cart_payload(in_stock=False), 'out of stock'),
    (_cart_payload(fee_value='N/A'), 'Handling Fee'),
    (_cart_payload(to_pay='₹1,000.01', total='1000.01', price=991), 'limit'),
    (_cart_payload(to_pay='₹250.00', total='249.00'), 'inconsistent totals'),
])
def test_checkout_review_blocks_invalid_or_over_budget_carts(local_test_dsn, monkeypatch, cart_override, expected_substring):
    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    state = {'addresses': _addr_payload(), 'cart': cart_override}
    calls = _install_fake_swiggy(monkeypatch, state)

    reply = _send_text(client, user_id, 'checkout')
    assert expected_substring in reply['text'].lower() or expected_substring in reply['text']
    assert 'reply_markup' not in reply
    assert 'checkout' not in calls


def test_checkout_review_blocked_by_active_uncertain_order_and_text_yes(local_test_dsn, monkeypatch):
    client, user_id, _store, attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    state = {'addresses': _addr_payload(), 'cart': _cart_payload()}
    calls = _install_fake_swiggy(monkeypatch, state)

    # Lock an unconfirmed order.
    attempt = attempts.acquire(user_id, 'c' * 64, 24900)
    assert attempts.mark_status(attempt.attempt_id, 'uncertain') is True

    reply = _send_text(client, user_id, 'checkout')
    assert 'in progress' in reply['text'].lower()
    assert 'reply_markup' not in reply
    assert calls == []

    # Typing "yes" never calls checkout.
    clarify_client, clarify_user, _s, _a = _setup_webhook(
        local_test_dsn,
        interpreter=_FixedInterpreter('clarify', prompt='What would you like to do?'),
    )
    yes_reply = _send_text(clarify_client, clarify_user, 'yes')
    assert 'reply_markup' not in yes_reply
    assert calls == []


def test_checkout_review_fetches_addresses_and_cart_concurrently(local_test_dsn, monkeypatch):
    import email.message
    import threading

    from app.http_pool import HTTPS_POOL, HttpResponse

    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    barrier = threading.Barrier(2, timeout=2.0)

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        payload = json.loads(body)
        rpc_method = payload['method']
        if rpc_method == 'notifications/initialized':
            return HttpResponse(status=202, headers=email.message.Message(), body=b'')
        if rpc_method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif rpc_method == 'tools/list':
            result = {'tools': [{'name': n} for n in ('get_addresses', 'get_cart')]}
        else:
            name = payload['params']['name']
            if name in ('get_addresses', 'get_cart'):
                barrier.wait()
            result = _addr_payload() if name == 'get_addresses' else _cart_payload()
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'),
        )

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    review = _send_text(client, user_id, 'checkout')
    assert 'Checkout review:' in review['text']
    assert '₹249' in review['text']


def test_fresh_checkout_review_invalidates_previous_button(local_test_dsn, monkeypatch):
    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    state = {'addresses': _addr_payload(), 'cart': _cart_payload()}
    _install_fake_swiggy(monkeypatch, state)

    first = _send_text(client, user_id, 'checkout')
    first_token = first['reply_markup']['inline_keyboard'][0][0]['callback_data']
    second = _send_text(client, user_id, 'checkout')
    second_token = second['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert first_token != second_token

    stale = _tap(client, user_id, first_token)
    assert 'expired' in stale['text'].lower()
    fresh = _tap(client, user_id, second_token)
    assert fresh['text'] == 'Live ordering is turned off. No order was placed.'


def test_checkout_review_sanitizes_control_chars_and_caps_length(local_test_dsn, monkeypatch):
    client, user_id, _store, _attempts = _setup_webhook(local_test_dsn, interpreter=_FixedInterpreter('checkout_request'))
    items = [{
        'spinId': f'spin-{i}',
        'skuId': f'sku-{i}',
        'itemName': f'Milk {i}\nTo Pay: ₹1' + ' x' * 80,
        'itemVariant': '1 L\r\nFake',
        'quantity': 1,
        'isInStockAndAvailable': True,
        'discountedFinalPrice': 10,
    } for i in range(40)]
    cart = {'structuredContent': {
        'items': items,
        'billBreakdown': {
            'lineItems': [{'label': 'Item Total\nFake: ₹1', 'value': '₹400'}],
            'toPay': {'label': 'To Pay', 'value': '₹400'},
        },
        'cartTotalAmount': '400',
    }}
    _install_fake_swiggy(monkeypatch, {'addresses': _addr_payload(), 'cart': cart})

    review = _send_text(client, user_id, 'checkout')
    assert len(review['text']) <= 4096
    assert '\nTo Pay: ₹1' not in review['text']
    assert '\r' not in review['text']
