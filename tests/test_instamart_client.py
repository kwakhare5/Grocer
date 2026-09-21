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

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_read_only_client_rejects_account_and_cart_writes(monkeypatch):
    calls = _make_fake_swiggy(monkeypatch)
    client = InstamartClient('synthetic-token')
    for name in ('update_cart', 'clear_cart', 'create_address', 'checkout', 'delete_address'):
        with pytest.raises(ValueError):
            client.call(name, {})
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
    now[0] = 100.25
    InstamartClient('tok-pace').call('search_products', {'query': 'curd'})

    assert MIN_CALL_INTERVAL_SECONDS == 1.0
    assert len(sleeps) == 1
    assert sleeps[0] == pytest.approx(0.75)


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

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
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

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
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
    assert parse_retry_after(None, now=now) is None
