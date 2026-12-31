
import pytest

from app.shopping import Shopping


def test_stale_address_tap_does_not_discard_new_choice(local_test_dsn, monkeypatch):
    import io
    import json

    from cryptography.fernet import Fernet

    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection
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

    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection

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
    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection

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
    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection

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
    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection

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
