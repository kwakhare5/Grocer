import time

from app.shopping import Shopping


def test_stale_address_tap_does_not_discard_new_choice():
    shopping = Shopping(None)
    shopping._choices['a_new'] = (time.monotonic() + 600, 'milk', 'synthetic-address')
    assert shopping.choose('a_old') == 'That choice expired. Please search again.'
    assert 'a_new' in shopping._choices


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
    monkeypatch.setattr('urllib.request.OpenerDirector.open', synthetic_open)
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
