import email.message
import io
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from urllib.error import HTTPError

import pytest

import app.instamart_client as client_module
from app.instamart_client import (
    MIN_CALL_INTERVAL_SECONDS,
    InstamartClient,
    SwiggyAuthError,
    SwiggyRateLimitError,
    parse_retry_after,
    parse_rpc_response,
)
from tests.http_fakes import patch_https_pool


def _make_fake_swiggy(monkeypatch, *, tools=None, on_call=None):
    calls = []
    tool_list = tools if tools is not None else ['get_addresses', 'search_products', 'get_cart']

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        calls.append((request.get_header('Authorization'), method, payload.get('params')))
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': name} for name in tool_list]}
        elif on_call is not None:
            result = on_call(request, payload)
        else:
            result = {'structuredContent': {'success': True, 'data': {'products': []}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_read_only_client_rejects_account_and_cart_writes(monkeypatch):
    calls = _make_fake_swiggy(monkeypatch)
    client = InstamartClient('synthetic-token')
    for name in (
        'update_cart',
        'clear_cart',
        'add_gift_pack_to_cart',
        'create_address',
        'delete_address',
        'report_error',
        'track_order',
        'checkout',
        'confirm_order',
    ):
        with pytest.raises(ValueError):
            client.call(name, {})
        with pytest.raises(ValueError):
            client.raw_call(name, {})
    assert calls == []


def test_get_cart_is_allowlisted_as_read_only(monkeypatch):
    def on_call(_req, payload):
        assert payload['params']['name'] == 'get_cart'
        return {'structuredContent': {'success': True, 'data': {'products': []}}}

    calls = _make_fake_swiggy(monkeypatch, on_call=on_call)
    result = InstamartClient('tok-cart').call('get_cart', {})
    assert result == {'success': True, 'data': {'products': []}}
    assert [c[1] for c in calls] == ['initialize', 'notifications/initialized', 'tools/list', 'tools/call']


def test_serial_pacing_uses_one_second_interval(monkeypatch):
    _make_fake_swiggy(monkeypatch)
    sleeps = []
    now = [100.0]
    monkeypatch.setattr(client_module.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(client_module.time, 'sleep', lambda d: sleeps.append(d))

    InstamartClient('tok-pace').call('search_products', {'query': 'milk'})
    # Handshake calls (initialize, notifications/initialized, tools/list) and tools/call are each paced.
    assert sleeps == [pytest.approx(1.0), pytest.approx(2.0), pytest.approx(3.0)]
    sleeps.clear()
    now[0] = 103.25
    InstamartClient('tok-pace').call('search_products', {'query': 'curd'})

    assert MIN_CALL_INTERVAL_SECONDS == 1.0
    assert sleeps == [pytest.approx(0.75)]


def test_session_reused_for_same_token_and_cleared_on_token_change(monkeypatch):
    calls = _make_fake_swiggy(monkeypatch)

    InstamartClient('tok-one').call('search_products', {'query': 'milk'})
    InstamartClient('tok-one').call('get_addresses', {})
    assert [c[1] for c in calls] == [
        'initialize', 'notifications/initialized', 'tools/list', 'tools/call', 'tools/call',
    ]

    InstamartClient('tok-two').call('search_products', {'query': 'bread'})
    assert [c[1] for c in calls] == [
        'initialize', 'notifications/initialized', 'tools/list', 'tools/call', 'tools/call',
        'initialize', 'notifications/initialized', 'tools/list', 'tools/call',
    ]

    # Cache holds only the latest token, so switching back to tok-one re-initializes.
    InstamartClient('tok-one').call('get_addresses', {})
    assert [c[1] for c in calls][-4:] == [
        'initialize', 'notifications/initialized', 'tools/list', 'tools/call',
    ]


def test_session_cache_cleared_on_auth_error(monkeypatch):
    fail = [False]

    def on_call(_req, payload):
        if fail[0]:
            return None  # unreachable
        return {'structuredContent': {'success': True, 'data': {'products': []}}}

    calls = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        calls.append(method)
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'search_products'}]}
        elif fail[0]:
            return io.BytesIO(json.dumps({
                'jsonrpc': '2.0', 'id': payload['id'],
                'error': {'code': -32001, 'message': 'expired'},
            }).encode())
        else:
            result = on_call(request, payload)
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    InstamartClient('tok-auth').call('search_products', {'query': 'milk'})
    fail[0] = True
    with pytest.raises(SwiggyAuthError):
        InstamartClient('tok-auth').call('search_products', {'query': 'milk'})
    fail[0] = False
    InstamartClient('tok-auth').call('search_products', {'query': 'milk'})

    assert calls.count('initialize') == 2


def test_http_429_raises_rate_limit_without_retrying_or_sleeping(monkeypatch):
    attempts = []
    sleeps = []

    def fake_open(_self, request, timeout):
        attempts.append(request.full_url)
        headers = email.message.Message()
        headers['Retry-After'] = '12'
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda d: sleeps.append(d))

    with pytest.raises(SwiggyRateLimitError) as exc_info:
        InstamartClient('tok-429').call('search_products', {'query': 'milk'})

    assert exc_info.value.retry_after == 12
    assert len(attempts) == 1
    assert sleeps == []


def test_json_rpc_rate_limit_and_auth_errors_are_identified():
    with pytest.raises(SwiggyAuthError):
        parse_rpc_response(b'{"jsonrpc":"2.0","id":1,"error":{"code":-32001,"message":"expired"}}', 1)
    with pytest.raises(SwiggyRateLimitError) as exc_info:
        parse_rpc_response(b'{"jsonrpc":"2.0","id":1,"error":{"code":-32000,"message":"rate limited"}}', 1)
    assert exc_info.value.retry_after is None


def test_parse_retry_after_handles_seconds_dates_bounds_and_invalid():
    now = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after('15', now=now) == 15
    assert parse_retry_after('9999', now=now) == 300
    assert parse_retry_after('0', now=now) is None
    assert parse_retry_after('-5', now=now) is None
    future_date = format_datetime(now + timedelta(seconds=27), usegmt=True)
    assert parse_retry_after(future_date, now=now) == 27
    far_future = format_datetime(now + timedelta(hours=2), usegmt=True)
    assert parse_retry_after(far_future, now=now) == 300
    past_date = format_datetime(now - timedelta(seconds=10), usegmt=True)
    assert parse_retry_after(past_date, now=now) is None
    assert parse_retry_after('not-a-date', now=now) is None
    assert parse_retry_after('٢', now=now) is None
    assert parse_retry_after('²', now=now) is None
    assert parse_retry_after(None, now=now) is None


def test_call_cart_write_checks_content_text_when_structured_content_empty(monkeypatch):
    from app.instamart_results import SwiggyToolError

    cases = [
        {'structuredContent': {}, 'content': [{'text': json.dumps({'status': 'error'})}]},
        {'structuredContent': {}, 'content': [{'text': json.dumps({'status': 500})}]},
        {'structuredContent': {}, 'content': [{'text': json.dumps({'errors': ['boom']})}]},
        {'structuredContent': {}, 'content': [{'text': json.dumps({'success': False})}]},
    ]
    for payload in cases:
        _make_fake_swiggy(monkeypatch, tools=['update_cart'], on_call=lambda _r, _p, pl=payload: pl)
        with pytest.raises(SwiggyToolError):
            InstamartClient('tok-empty-sc').call_cart_write('update_cart', {'items': []})


def test_rate_limit_advances_last_call_by_retry_after(monkeypatch):
    now = [200.0]
    monkeypatch.setattr(client_module.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    def fake_open(_self, request, timeout):
        headers = email.message.Message()
        headers['Retry-After'] = '15'
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    patch_https_pool(monkeypatch, fake_open)
    with pytest.raises(SwiggyRateLimitError):
        InstamartClient('tok-ra').call('get_cart', {})
    assert client_module._LAST_CALL == pytest.approx(215.0)

    # JSON-RPC -32000 also advances _LAST_CALL when ahead of current value.
    now[0] = 250.0

    def fake_rpc_rl(_self, request, timeout):
        payload = json.loads(request.data)
        if payload['method'] == 'initialize':
            return io.BytesIO(json.dumps({
                'jsonrpc': '2.0', 'id': payload['id'],
                'error': {'code': -32000, 'message': 'rate limited'},
            }).encode())
        raise AssertionError('unexpected call')

    patch_https_pool(monkeypatch, fake_rpc_rl)
    with pytest.raises(SwiggyRateLimitError):
        InstamartClient('tok-ra-rpc').call('get_cart', {})
    assert client_module._LAST_CALL == pytest.approx(251.0)


def test_session_lock_not_held_during_pacing_sleep(monkeypatch):
    import threading

    _make_fake_swiggy(monkeypatch)
    saw_unlocked = []
    client_module.clear_session_cache()
    monkeypatch.setattr(client_module, '_LAST_CALL', 1000.0)
    monkeypatch.setattr(client_module.time, 'monotonic', lambda: 1000.0)

    def check_lock(_delay):
        t = threading.Thread(target=lambda: saw_unlocked.append(client_module._SESSION_LOCK.acquire(blocking=False)))
        t.start()
        t.join(timeout=1.0)
        if saw_unlocked and saw_unlocked[-1]:
            client_module._SESSION_LOCK.release()

    monkeypatch.setattr(client_module.time, 'sleep', check_lock)
    InstamartClient('tok-lock').call('get_cart', {})
    assert saw_unlocked
    assert all(saw_unlocked)


def test_idempotency_flags_for_reads_writes_and_handshake(monkeypatch):
    from app.http_pool import HTTPS_POOL, HttpResponse

    seen = []

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        payload = json.loads(body)
        rpc_method = payload['method']
        op = payload['params']['name'] if rpc_method == 'tools/call' else rpc_method
        seen.append((op, idempotent, timeout, max_bytes))
        if rpc_method == 'notifications/initialized':
            return HttpResponse(status=202, headers=email.message.Message(), body=b'')
        if rpc_method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif rpc_method == 'tools/list':
            result = {'tools': [
                {'name': n} for n in (
                    'get_cart', 'update_cart', 'clear_cart', 'check_payment_status', 'checkout', 'confirm_order',
                )
            ]}
        else:
            result = {'structuredContent': {'success': True, 'data': {'items': []}}}
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode(),
        )

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    client = InstamartClient('tok-idem')
    client.call('get_cart', {})
    client.call_cart_write('update_cart', {'items': []})
    client.call_cart_write('clear_cart', {})
    client.call_payment_status({'paasId': 'p1'})
    client.call_checkout_write('checkout', {'addressId': 'a1'}, live_checkout_enabled=True)
    client.call_checkout_write('confirm_order', {'orderId': 'o1'}, live_checkout_enabled=True)

    assert seen == [
        ('initialize', True, 15, 1048576),
        ('notifications/initialized', False, 15, 1048576),
        ('tools/list', True, 15, 1048576),
        ('get_cart', True, 15, 1048576),
        ('update_cart', False, 15, 1048576),
        ('clear_cart', False, 15, 1048576),
        ('check_payment_status', False, 15, 1048576),
        ('checkout', False, 15, 1048576),
        ('confirm_order', False, 15, 1048576),
    ]


def test_response_too_large_maps_to_swiggy_tool_error(monkeypatch):
    from app.http_pool import HTTPS_POOL, ResponseTooLargeError
    from app.instamart_results import SwiggyToolError

    def too_large(*_args, **_kwargs):
        raise ResponseTooLargeError('too big')

    monkeypatch.setattr(HTTPS_POOL, 'request', too_large)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    with pytest.raises(SwiggyToolError, match='Swiggy response too large'):
        InstamartClient('tok-big').call('get_cart', {})


def test_concurrent_cold_calls_handshake_once_and_warm_calls_run_in_parallel(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    from app.http_pool import HTTPS_POOL, HttpResponse

    lock = threading.Lock()
    methods = []
    warm_barrier = threading.Barrier(2, timeout=2.0)

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        payload = json.loads(body)
        rpc_method = payload['method']
        with lock:
            methods.append(rpc_method)
        if rpc_method == 'notifications/initialized':
            return HttpResponse(status=202, headers=email.message.Message(), body=b'')
        if rpc_method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif rpc_method == 'tools/list':
            result = {'tools': [{'name': 'search_products'}, {'name': 'get_cart'}]}
        else:
            # Both concurrent warm calls must reach HTTP I/O at the same time.
            if payload['params']['arguments'].get('parallel') is True:
                warm_barrier.wait()
            result = {'structuredContent': {'success': True, 'data': {'products': []}}}
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode(),
        )

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(InstamartClient('tok-par').call, 'search_products', {'query': 'a'})
        f2 = pool.submit(InstamartClient('tok-par').call, 'search_products', {'query': 'b'})
        f1.result()
        f2.result()

    assert methods.count('initialize') == 1
    assert methods.count('notifications/initialized') == 1
    assert methods.count('tools/list') == 1
    assert methods.count('tools/call') == 2

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(InstamartClient('tok-par').call, 'search_products', {'query': 'a', 'parallel': True})
        f2 = pool.submit(InstamartClient('tok-par').call, 'search_products', {'query': 'b', 'parallel': True})
        f1.result()
        f2.result()

    assert methods.count('initialize') == 1


@pytest.mark.parametrize('raw,expected', [
    (None, 1.0),
    ('', 1.0),
    ('0.5', 0.5),
    ('0.2', 0.2),
    ('5.0', 5.0),
    ('0.19', 1.0),
    ('5.1', 1.0),
    ('nan', 1.0),
    ('inf', 1.0),
    ('-1', 1.0),
    ('fast', 1.0),
])
def test_call_interval_seconds_validates_and_clamps_to_default(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv('SWIGGY_MIN_CALL_INTERVAL_SECONDS', raising=False)
    else:
        monkeypatch.setenv('SWIGGY_MIN_CALL_INTERVAL_SECONDS', raw)
    assert client_module.call_interval_seconds() == expected
