
import pytest

from app.shopping import Shopping


def test_stale_address_tap_does_not_discard_new_choice(local_test_dsn, monkeypatch):
    import io
    import json

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from tests.http_fakes import patch_https_pool

    def synthetic_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        else:
            result = {'structuredContent': {'success': True, 'data': {'products': []}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    patch_https_pool(monkeypatch, synthetic_open)
    monkeypatch.setattr('app.instamart_client._LAST_CALL', 0.0)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654320)
    store.save(87654320, PendingConnection('tok', None, expires_at=2000000000))
    shopping = Shopping(store)
    _, keyboard = shopping.search('milk')
    valid_choice = keyboard['inline_keyboard'][0][0]['callback_data']
    assert shopping.choose('a_old') == 'That choice expired. Please search again.'
    assert shopping.choose(valid_choice) == 'No available matching product found. Try another search.'


def test_old_address_choice_rejected_after_reconnect(local_test_dsn, monkeypatch):
    import io
    import json

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection

    calls = []
    def synthetic_open(_self, request, timeout):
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
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        else:
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, synthetic_open)
    monkeypatch.setattr('app.instamart_client._LAST_CALL', 0.0)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654321)
    store.save(87654321, PendingConnection('old', None, expires_at=2000000000))
    shopping = Shopping(store)
    _, keyboard = shopping.search('milk')
    choice = keyboard['inline_keyboard'][0][0]['callback_data']
    store.save(87654321, PendingConnection('new', None, expires_at=2000000000))
    before = len(calls)
    assert shopping.choose(choice) == 'That choice expired. Please search again.'
    assert len(calls) == before


@pytest.mark.parametrize('reconnect', [False, True])
def test_address_choice_refreshes_after_401(local_test_dsn, monkeypatch, reconnect):
    import io
    import json
    from urllib.error import HTTPError

    from cryptography.fernet import Fernet

    import app.instamart_client as client_module
    from app.connections import ConfirmedConnections, PendingConnection

    calls = []
    def synthetic_open(_self, request, timeout):
        client_module._LAST_CALL = 0
        if request.full_url.endswith('/auth/token'):
            calls.append('refresh')
            return io.BytesIO(b'{"access_token":"new","refresh_token":"new-refresh","token_type":"Bearer","expires_in":3600}')
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        elif request.get_header('Authorization') == 'Bearer old':
            if reconnect:
                store.save(87654322, PendingConnection('reconnected', 'other', expires_at=2000000000))
            raise HTTPError(request.full_url, 401, 'expired', {}, None)
        else:
            result = {'structuredContent': {'success': True, 'data': {'products': []}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, synthetic_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654322)
    store.save(87654322, PendingConnection('old', 'refresh', expires_at=2000000000))
    shopping = Shopping(store)
    _, keyboard = shopping.search('milk')
    choice = keyboard['inline_keyboard'][0][0]['callback_data']
    result = shopping.choose(choice)
    if reconnect:
        assert result == 'That choice expired. Please search again.'
        assert calls == []
    else:
        assert result == 'No available matching product found. Try another search.'
        assert calls == ['refresh']


@pytest.mark.parametrize('stage', ['wait', 'response'])
def test_search_rejects_connection_changed_during_provider_call(local_test_dsn, monkeypatch, stage):
    import io
    import json

    from cryptography.fernet import Fernet

    import app.instamart_client as client
    from app.connections import ConfirmedConnections, PendingConnection

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654323)
    store.save(87654323, PendingConnection('old', None, expires_at=2000000000))
    calls = []
    def synthetic_open(_self, request, timeout):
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
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {'addresses': [{'id': 'a', 'addressLine': 'First', 'isDefault': True}], 'pagination': {'total': 1, 'hasMore': False}, 'resolution': {}}}}
        else:
            if stage == 'response':
                store.save(87654323, PendingConnection('new', None, expires_at=2000000000))
            result = {'structuredContent': {'success': True, 'data': {'products': []}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    def synthetic_sleep(_delay):
        store.save(87654323, PendingConnection('new', None, expires_at=2000000000))
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, synthetic_open)
    monkeypatch.setattr(client, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client.time, 'sleep', synthetic_sleep if stage == 'wait' else lambda _: None)
    result, _ = Shopping(store).search('milk')
    assert result == 'Connection changed. Please search again.'
    if stage == 'wait':
        assert calls.count('initialize') == 1
        assert calls.count('search_products') == 0


@pytest.mark.parametrize('retry_after,expected', [
    ('15', 'Swiggy is busy right now. Please wait about 15 seconds and try again.'),
    ('1', 'Swiggy is busy right now. Please wait about 1 second and try again.'),
    (None, 'Swiggy is busy right now. Please wait a moment and try again.'),
])
def test_search_reports_rate_limit_honestly_without_retrying(local_test_dsn, monkeypatch, retry_after, expected):
    import email.message
    from urllib.error import HTTPError

    from cryptography.fernet import Fernet

    import app.instamart_client as client_module
    from app.connections import ConfirmedConnections, PendingConnection

    attempts = []

    def fake_open(_self, request, timeout):
        attempts.append(request.full_url)
        headers = email.message.Message()
        if retry_after is not None:
            headers['Retry-After'] = retry_after
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654324)
    store.save(87654324, PendingConnection('rate-tok', None, expires_at=2000000000))

    reply, keyboard = Shopping(store).search('milk')
    assert reply == expected
    assert keyboard is None
    assert len(attempts) == 1


def test_search_handles_rate_limited_outcome(local_test_dsn):
    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from app.conversation import Interpretation

    class RateLimitedInterpreter:
        def interpret(self, _text):
            return Interpretation('rate_limited')

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654330)
    store.save(87654330, PendingConnection('tok', None, expires_at=2000000000))
    reply, keyboard = Shopping(store, interpreter=RateLimitedInterpreter()).search('milk')
    assert reply == 'AI is busy right now. Please try again in a minute.'
    assert keyboard is None


def test_check_payment_status_button_and_text_wiring(local_test_dsn, monkeypatch):
    from types import SimpleNamespace

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from app.conversation import Interpretation

    class CheckoutInterpreter:
        def interpret(self, _text):
            return Interpretation('checkout_request')

    class FakeAttempts:
        def __init__(self):
            self.marked = []

        def get_active(self, _user_id):
            return SimpleNamespace(attempt_id='att-1', paas_id='paas-1', swiggy_order_id='ord-1')

        def mark_status(self, attempt_id, status, *, swiggy_order_id=None, paas_id=None):
            self.marked.append((attempt_id, status, swiggy_order_id, paas_id))
            return True

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654331)
    store.save(87654331, PendingConnection('tok', None, expires_at=2000000000))
    attempts = FakeAttempts()
    shopping = Shopping(store, interpreter=CheckoutInterpreter(), checkout_attempts=attempts)

    monkeypatch.setattr(
        'app.checkout_actions.InstamartClient.call_payment_status',
        lambda _self, _args, before_dispatch=None: {'structuredContent': {'paymentStatus': 'PAID', 'orderId': 'ord-1'}},
    )

    text, keyboard = shopping.search('checkout')
    assert 'waiting for confirmation' in text.lower()
    btn = keyboard['inline_keyboard'][0][0]
    assert btn['text'] == 'Check payment status'
    assert btn['callback_data'].startswith('co_ps_')

    reply, kb2 = shopping.choose_cart_action(btn['callback_data'])
    assert 'confirmed' in reply.lower()
    assert kb2 is None
    assert attempts.marked[-1][1] == 'confirmed'

    text_reply, kb3 = shopping.search('check payment status')
    assert 'confirmed' in text_reply.lower()
    assert kb3 is None


def test_lazy_ttl_bounds_cart_choices_and_uses_no_timer_threads(local_test_dsn, monkeypatch):
    import threading
    import time

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection

    def forbid_timer(*_args, **_kwargs):
        raise AssertionError('threading.Timer must not be used')

    monkeypatch.setattr(threading, 'Timer', forbid_timer)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654332)
    store.save(87654332, PendingConnection('tok', None, expires_at=2000000000))
    shopping = Shopping(store)

    now = time.monotonic()
    for i in range(120):
        shopping._store_cart_choices({f'ca_{i}': ('cancel', now + 600, f'msg {i}')})
    assert len(shopping._cart_choices) <= 100
    assert 'ca_0' not in shopping._cart_choices
    assert 'ca_119' in shopping._cart_choices

    # Expired entries are pruned on next read.
    shopping._cart_choices['ca_old'] = ('grp_old', ('cancel', now - 1, 'old'))
    text, _kb = shopping.choose_cart_action('ca_old')
    assert 'expired' in text.lower()
    assert 'ca_old' not in shopping._cart_choices


def test_shopping_session_handles_http_exception_and_pre_dispatch_auth(local_test_dsn, monkeypatch):
    import http.client
    from urllib.error import HTTPError

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from app.shopping_session import ReconnectRequired

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654333)
    store.save(87654333, PendingConnection('tok', 'ref', expires_at=1))
    snap = store.snapshot(87654333)
    shopping = Shopping(store)

    def fail_refresh(_rt):
        raise http.client.RemoteDisconnected('dropped')

    monkeypatch.setattr('app.shopping_session.refresh_token', fail_refresh)
    with pytest.raises(ReconnectRequired):
        shopping._refresh(snap)

    store.save(87654333, PendingConnection('tok', 'ref', expires_at=2000000000))
    snap2 = store.snapshot(87654333)

    def pre_dispatch_401(_self, _name, _args, *, expected_snapshot, on_dispatch):
        raise HTTPError('https://mcp.swiggy.com/im', 401, 'Unauthorized', {}, None)

    monkeypatch.setattr(shopping, '_write_call', lambda *a, **kw: pre_dispatch_401(shopping, *a, **kw))
    msg = shopping._dispatch_and_reread(
        'update_cart',
        {'items': []},
        snap2,
        unchanged='Nothing was added',
        uncertain='uncertain',
        reread_failed='reread',
        format_cart_reply=lambda t: t,
    )
    assert msg == 'Please sign in to Swiggy again. Nothing was added.'

    def http_exc_write(*_a, **_kw):
        raise http.client.BadStatusLine('bad')

    monkeypatch.setattr(shopping, '_write_call', http_exc_write)
    assert shopping._dispatch_and_reread(
        'update_cart',
        {'items': []},
        snap2,
        unchanged='Nothing was added',
        uncertain='uncertain',
        reread_failed='reread',
        format_cart_reply=lambda t: t,
    ) == 'uncertain'


def test_choose_catches_runtime_error_and_cart_inc_uses_current_address(local_test_dsn, monkeypatch):
    import io
    import json

    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from tests.http_fakes import patch_https_pool

    update_args = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart')]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        elif payload['params']['name'] == 'get_cart':
            qty = 2 if update_args else 1
            result = {'structuredContent': {'success': True, 'data': {'items': [{
                'spinId': 's1', 'skuId': 'k1', 'itemName': 'Milk', 'itemVariant': '1 L',
                'quantity': qty, 'discountedFinalPrice': 60 * qty, 'isInStockAndAvailable': True,
            }]}}}
        elif payload['params']['name'] == 'update_cart':
            update_args.append(payload['params']['arguments'])
            result = {'structuredContent': {'success': True, 'data': {}}}
        else:
            raise RuntimeError('search boom')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr('app.instamart_client._LAST_CALL', 0.0)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 87654334)
    store.save(87654334, PendingConnection('tok', None, expires_at=2000000000))
    shopping = Shopping(store)

    _, kb = shopping.search('milk')
    key = kb['inline_keyboard'][0][0]['callback_data']
    assert shopping.choose(key) == 'Could not search Swiggy. Check your connection and try again.'

    # Cart +1 button does not pin stale address_id captured when cart was rendered.
    shopping._active_address_id = 'a'
    _text, cart_kb = shopping.cart_view()
    inc_key = cart_kb['inline_keyboard'][0][1]['callback_data']
    shopping._active_address_id = 'b'
    shopping.choose_cart_action(inc_key)
    assert update_args[0]['selectedAddressId'] == 'b'
