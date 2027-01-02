import http.client
import io
import json
import time
from pathlib import Path
from secrets import randbits
from urllib.error import HTTPError

import psycopg
import pytest
from cryptography.fernet import Fernet

import app.instamart_client as client_module
from app.checkout_attempts import CheckoutAttempts
from app.connections import ConfirmedConnections, PendingConnection
from app.instamart_client import InstamartClient
from app.shopping import Shopping

_MIGRATION = Path(__file__).resolve().parent.parent / 'migrations' / '003_checkout_attempts.sql'


def _cart_payload():
    return {'structuredContent': {
        'items': [{
            'spinId': 'spin-1',
            'skuId': 'sku-1',
            'itemName': 'Amul Taaza',
            'itemVariant': '1 L',
            'quantity': 1,
            'isInStockAndAvailable': True,
            'discountedFinalPrice': 70,
        }],
        'billBreakdown': {
            'lineItems': [
                {'label': 'Item Total', 'value': '₹70'},
                {'label': 'Handling Fee', 'value': '₹5'},
            ],
            'toPay': {'label': 'To Pay', 'value': '₹75'},
        },
        'cartTotalAmount': '75',
    }}


def _addr_payload():
    return {'structuredContent': {
        'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
        'pagination': {'total': 1, 'hasMore': False},
        'resolution': {'defaultAddressId': 'addr-1'},
    }}


def _setup_shopping(local_test_dsn, *, live_enabled=True):
    user_id = randbits(31) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(
        user_id,
        PendingConnection(
            access_token='tok-live-synthetic',
            refresh_token='ref-live-synthetic',
            expires_at=int(time.time()) + 3600,
        ),
    )
    sql = _MIGRATION.read_text(encoding='utf-8')
    with psycopg.connect(local_test_dsn) as conn:
        if conn.execute("SELECT to_regclass('public.grocer_checkout_attempts')").fetchone()[0] is None:
            conn.execute(sql)
            conn.commit()
    attempts = CheckoutAttempts(local_test_dsn)
    shopping = Shopping(store, checkout_attempts=attempts, live_checkout_enabled=live_enabled)
    return shopping, user_id, attempts


def _install_fake_swiggy(monkeypatch, *, checkout_handler, status_handler=None, attempts=None, user_id=None):
    calls = []
    lock_seen_before_checkout = []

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
            result = {'tools': [
                {'name': n} for n in (
                    'get_addresses', 'get_cart', 'get_payment_options',
                    'checkout', 'confirm_order', 'check_payment_status',
                )
            ]}
        elif method == 'tools/call':
            name = payload['params']['name']
            args = payload['params'].get('arguments', {})
            calls.append((name, args))
            if name == 'get_addresses':
                result = _addr_payload()
            elif name == 'get_cart':
                result = _cart_payload()
            elif name == 'checkout':
                if attempts is not None and user_id is not None:
                    lock_seen_before_checkout.append(attempts.get_active(user_id))
                result = checkout_handler(args)
            elif name == 'check_payment_status':
                assert args.get('finalize') is False
                result = status_handler(args)
            else:
                raise AssertionError(f'Unexpected tool call: {name}')
        else:
            raise AssertionError(f'Unexpected method: {method}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'))

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls, lock_seen_before_checkout


def test_client_guards_checkout_and_payment_status():
    client = InstamartClient('tok')
    for tool in ('checkout', 'confirm_order', 'check_payment_status'):
        with pytest.raises(ValueError):
            client.raw_call(tool, {})
    with pytest.raises(PermissionError):
        client.call_checkout_write('checkout', {'addressId': 'a1'}, live_checkout_enabled=False)
    with pytest.raises(ValueError):
        client.call_checkout_write(
            'checkout', {'addressId': 'a1', 'confirmDuplicate': True}, live_checkout_enabled=True,
        )
    with pytest.raises(ValueError):
        client.call_checkout_write('update_cart', {}, live_checkout_enabled=True)
    with pytest.raises(ValueError):
        client.call_payment_status({})
    with pytest.raises(ValueError):
        client.call_payment_status({'paasId': 'p1', 'finalize': True})


def test_live_checkout_writes_lock_before_dispatch_and_handles_timeout_as_uncertain(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)

    def fail_timeout(_args):
        raise HTTPError('https://mcp.swiggy.com/im', 504, 'Gateway Timeout', None, None)

    calls, seen_locks = _install_fake_swiggy(
        monkeypatch, checkout_handler=fail_timeout, attempts=attempts, user_id=user_id,
    )

    _text, kb = shopping.request_checkout()
    token = kb['inline_keyboard'][0][0]['callback_data']
    reply, _ = shopping.choose_cart_action(token)

    assert 'Do not reorder' in reply
    checkout_calls = [args for name, args in calls if name == 'checkout']
    assert checkout_calls == [{'addressId': 'addr-1'}]
    # Persistent lock existed BEFORE calling Swiggy checkout.
    assert len(seen_locks) == 1
    assert seen_locks[0] is not None
    assert seen_locks[0].status == 'dispatched'

    active = attempts.get_active(user_id)
    assert active is not None
    assert active.status == 'uncertain'

    # Subsequent checkout review is blocked.
    blocked_text, blocked_kb = shopping.request_checkout()
    assert 'in progress' in blocked_text.lower()
    assert blocked_kb is None


def test_pending_checkout_saves_paas_id_and_status_check_resolves_without_second_write(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)

    def pending_checkout(_args):
        return {'structuredContent': {'paasId': 'paas-999', 'orderId': 'ord-888', 'status': 'PENDING_PAYMENT'}}

    def paid_status(args):
        assert args['paasId'] == 'paas-999'
        assert args['orderId'] == 'ord-888'
        return {'structuredContent': {'paymentStatus': 'PAID', 'orderId': 'ord-888'}}

    calls, _ = _install_fake_swiggy(
        monkeypatch, checkout_handler=pending_checkout, status_handler=paid_status, attempts=attempts, user_id=user_id,
    )

    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'waiting for payment' in reply.lower()

    active = attempts.get_active(user_id)
    assert active is not None
    assert active.status == 'uncertain'
    assert active.paas_id == 'paas-999'
    assert active.swiggy_order_id == 'ord-888'

    status_reply = shopping.check_active_payment_status()
    assert 'confirmed' in status_reply.lower()
    assert attempts.get_active(user_id) is None
    assert [name for name, _ in calls if name in ('checkout', 'confirm_order', 'check_payment_status')] == [
        'checkout', 'check_payment_status',
    ]


def test_live_checkout_confirmed_immediately(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)
    calls, _ = _install_fake_swiggy(
        monkeypatch,
        checkout_handler=lambda _args: {'structuredContent': {'orderId': 'ord-123', 'orderStatus': 'CONFIRMED'}},
        attempts=attempts,
        user_id=user_id,
    )

    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'Order confirmed on Swiggy for ₹75.' == reply
    assert attempts.get_active(user_id) is None
    assert sum(1 for name, _ in calls if name == 'checkout') == 1


def test_extract_status_token_prefers_inner_status_over_outer_success():
    from app.checkout_actions import _extract_status_token

    assert _extract_status_token(
        {'status': 'SUCCESS', 'data': {'orderStatus': 'PAYMENT_PENDING'}}
    ) == 'PAYMENT_PENDING'
    assert _extract_status_token(
        {'status': 'SUCCESS', 'data': {'paymentStatus': 'FAILED'}}
    ) == 'FAILED'
    assert _extract_status_token(
        {'status': 'SUCCESS', 'orderStatus': 'PENDING_PAYMENT'}
    ) == 'PENDING_PAYMENT'
    assert _extract_status_token(
        {'data': {'orderStatus': 'CONFIRMED', 'paymentStatus': 'FAILED'}}
    ) == 'FAILED'
    assert _extract_status_token(
        {'data': {'orderStatus': 'CONFIRMED', 'paymentStatus': 'PAYMENT_PENDING'}}
    ) == 'PAYMENT_PENDING'
    assert _extract_status_token(
        {'status': 'SUCCESS', 'data': {'orderStatus': 'CONFIRMED'}}
    ) == 'CONFIRMED'


def test_outer_success_with_inner_payment_pending_keeps_lock_uncertain(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)
    _install_fake_swiggy(
        monkeypatch,
        checkout_handler=lambda _args: {
            'structuredContent': {
                'status': 'SUCCESS',
                'data': {'paasId': 'paas-77', 'orderId': 'ord-77', 'orderStatus': 'PAYMENT_PENDING'},
            }
        },
        attempts=attempts,
        user_id=user_id,
    )

    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'waiting for payment' in reply.lower()
    active = attempts.get_active(user_id)
    assert active is not None
    assert active.status == 'uncertain'


def test_live_checkout_aborts_before_dispatch_when_connection_changes(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)
    calls = []
    store = shopping._store
    rotated = [False]

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        import email.message

        from app.http_pool import HttpResponse

        payload = json.loads(body)
        rpc_method = payload['method']
        if rpc_method == 'notifications/initialized':
            return HttpResponse(status=202, headers=email.message.Message(), body=b'')
        if rpc_method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif rpc_method == 'tools/list':
            result = {'tools': [{'name': n} for n in ('get_addresses', 'get_cart', 'checkout')]}
        else:
            name = payload['params']['name']
            calls.append(name)
            if name == 'get_addresses':
                result = _addr_payload()
            elif name == 'get_cart':
                result = _cart_payload()
            else:
                raise AssertionError('checkout must not be dispatched after snapshot change')
            if calls.count('get_cart') == 2 and not rotated[0]:
                # Simulate disconnect/reconnect right before checkout write dispatch.
                original_call = client_module.InstamartClient.call_checkout_write

                def rotate_then_call(self, *args, **kwargs):
                    rotated[0] = True
                    store.save(
                        user_id,
                        PendingConnection(
                            access_token='tok-new',
                            refresh_token='ref-new',
                            expires_at=int(time.time()) + 3600,
                        ),
                    )
                    return original_call(self, *args, **kwargs)

                monkeypatch.setattr(client_module.InstamartClient, 'call_checkout_write', rotate_then_call)
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'),
        )

    from app.http_pool import HTTPS_POOL

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'Connection changed. No order was placed.' == reply
    assert 'checkout' not in calls
    assert attempts.get_active(user_id) is None


def test_http_exception_transitions_checkout_to_uncertain_and_keeps_payment_check_closed(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)

    def truncated(_args):
        raise http.client.IncompleteRead(b'{"partial":')

    _install_fake_swiggy(
        monkeypatch, checkout_handler=truncated, attempts=attempts, user_id=user_id,
    )
    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'Do not reorder' in reply
    active = attempts.get_active(user_id)
    assert active is not None
    assert active.status == 'uncertain'
    assert active.paas_id is None
    # With no paas_id, payment status check must keep lock closed without calling Swiggy.
    assert 'Do not reorder' in shopping.check_active_payment_status()
    assert attempts.get_active(user_id) is not None

    # Now with a paas_id, HTTPException during payment status check stays uncertain.
    attempts.record_refs(active.attempt_id, paas_id='paas-err')
    _install_fake_swiggy(
        monkeypatch,
        checkout_handler=truncated,
        status_handler=lambda _args: (_ for _ in ()).throw(http.client.BadStatusLine('')),
        attempts=attempts,
        user_id=user_id,
    )
    assert 'Do not reorder' in shopping.check_active_payment_status()
    assert attempts.get_active(user_id) is not None


def test_post_dispatch_mark_status_failure_or_false_returns_uncertain(local_test_dsn, monkeypatch):
    shopping, user_id, attempts = _setup_shopping(local_test_dsn, live_enabled=True)
    _install_fake_swiggy(
        monkeypatch,
        checkout_handler=lambda _args: {'structuredContent': {'orderId': 'ord-1', 'orderStatus': 'CONFIRMED'}},
        attempts=attempts,
        user_id=user_id,
    )

    monkeypatch.setattr(attempts, 'mark_status', lambda *_a, **_kw: False)
    _text, kb = shopping.request_checkout()
    reply, _ = shopping.choose_cart_action(kb['inline_keyboard'][0][0]['callback_data'])
    assert 'Do not reorder' in reply

    def db_boom(*_a, **_kw):
        raise psycopg.OperationalError('db down')

    monkeypatch.setattr(attempts, 'mark_status', db_boom)
    # Clean active row using real SQL so we can run a second checkout.
    with psycopg.connect(local_test_dsn) as conn:
        conn.execute(
            "UPDATE grocer_checkout_attempts SET status = 'failed' WHERE telegram_user_id = %s",
            (user_id,),
        )
        conn.commit()
    _text, kb2 = shopping.request_checkout()
    reply2, _ = shopping.choose_cart_action(kb2['inline_keyboard'][0][0]['callback_data'])
    assert 'Do not reorder' in reply2
