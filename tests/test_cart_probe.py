import email.message
import io
import json
from urllib.error import HTTPError

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.pending_connection import PendingConnection
from app.production import create_production_app


def _settings(dsn):
    return {
        'GROCER_HOSTED_ENABLED': '1',
        'GROCER_WEBHOOK_SECRET': 'probe-secret',
        'GROCER_DATABASE_URL': dsn,
        'GROCER_ENCRYPTION_KEY': Fernet.generate_key().decode(),
        'GROCER_TELEGRAM_USER_ID': '123',
        'GROCER_CLIENT_ID': 'client',
        'GROCER_CALLBACK_URL': 'https://example.test/oauth/callback',
        'GROCER_REGISTERED_CALLBACK_URL': 'https://example.test/oauth/callback',
        'GROCER_BOT_USERNAME': 'ExampleBot',
        'GROCER_TELEGRAM_TOKEN': '123:synthetic',
        'GROCER_CALLBACK_VERIFIED': '1',
        'GROCER_LOGGING_VERIFIED': '1',
        'GROCER_SINGLE_PROCESS': '1',
        'GROQ_API_KEY': 'gsk_synthetic',
    }


def _seed_connection(config, token='super-secret-bearer-token-999'):
    store = ConfirmedConnections(
        config['GROCER_DATABASE_URL'],
        config['GROCER_ENCRYPTION_KEY'].encode('ascii'),
        123,
    )
    store.save(123, PendingConnection(token, 'super-secret-refresh', expires_at=2000000000))
    return store


def test_cart_probe_disabled_when_hosted_mode_off():
    client = TestClient(create_production_app({'GROCER_WEBHOOK_SECRET': 'probe-secret'}))
    resp = client.post('/internal/cart-probe', headers={'X-Telegram-Bot-Api-Secret-Token': 'probe-secret'})
    assert resp.status_code == 404


def test_cart_probe_rejects_missing_or_wrong_secret(local_test_dsn, monkeypatch):
    def fail_open(_self, _request, timeout):
        raise AssertionError('Swiggy must not be called on unauthorized probe')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fail_open)
    client = TestClient(create_production_app(_settings(local_test_dsn)))
    assert client.post('/internal/cart-probe').status_code == 403
    assert client.post('/internal/cart-probe', headers={'X-Telegram-Bot-Api-Secret-Token': 'wrong'}).status_code == 403


def test_cart_probe_redacts_all_personal_values_and_skips_addresses_when_not_required(local_test_dsn, monkeypatch):
    config = _settings(local_test_dsn)
    _seed_connection(config)
    calls = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        calls.append(payload['params']['name'] if method == 'tools/call' else method)
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{
                'name': 'get_cart',
                'description': 'Private example 9876543210',
                'inputSchema': {'type': 'object', 'properties': {}, 'required': []},
            }]}
        elif payload['params']['name'] == 'get_cart':
            result = {
                'isError': False,
                'structuredContent': {
                    'success': True,
                    'data': {
                        'items': [{
                            'displayName': 'Amul Taaza Toned Milk',
                            'quantity': 2,
                            'linePrice': 112.5,
                            'id': 'uuid-secret-1234',
                        }],
                        'bill': {
                            'itemTotal': 112.5,
                            'deliveryFee': 15,
                            'totalAmount': 127.5,
                            'userAddress': '42 Secret Street, Mumbai',
                            'phone': '9876543210',
                        },
                        'map_with_dynamic_key': {
                            '9876543210': 'sensitive',
                            '123e4567-e89b-12d3-a456-426614174000': 42,
                        },
                    },
                },
            }
        else:
            raise AssertionError(f'Unexpected tool call: {payload}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    client = TestClient(create_production_app(config))
    resp = client.post('/internal/cart-probe', headers={'X-Telegram-Bot-Api-Secret-Token': 'probe-secret'})
    assert resp.status_code == 200
    body = resp.json()
    raw_text = json.dumps(body)

    assert body['status'] == 'ok'
    assert body['tool_found'] is True
    assert body['called_get_addresses'] is False
    assert body['called_get_cart'] is True
    assert 'get_addresses' not in calls
    assert calls.count('get_cart') == 1

    # Verify strict redaction: no personal values, names, prices, IDs, or tokens appear.
    for forbidden in (
        'Amul Taaza', '112.5', '127.5', 'Secret Street', 'Mumbai', '9876543210',
        'uuid-secret-1234', '123e4567-e89b-12d3-a456-426614174000',
        'super-secret-bearer-token-999', 'super-secret-refresh',
    ):
        assert forbidden not in raw_text

    data_shape = body['result']['structuredContentShape']['data']
    assert data_shape['items']['length'] == 1
    assert data_shape['items']['item']['displayName'] == 'str'
    assert data_shape['items']['item']['quantity'] == 'int'
    assert data_shape['items']['item']['linePrice'] == 'float'
    assert data_shape['bill']['totalAmount'] == 'float'
    assert '<redacted_key>' in data_shape['map_with_dynamic_key']


def test_cart_probe_fetches_address_when_get_cart_requires_it(local_test_dsn, monkeypatch):
    config = _settings(local_test_dsn)
    _seed_connection(config)
    calls = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        calls.append(payload['params']['name'] if method == 'tools/call' else method)
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [
                {'name': 'get_addresses', 'inputSchema': {'type': 'object', 'properties': {}, 'required': []}},
                {
                    'name': 'get_cart',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {'addressId': {'type': 'string'}},
                        'required': ['addressId'],
                    },
                },
            ]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'addr-secret-1', 'addressLine': 'Private Home'}],
                'pagination': {'total': 1, 'hasMore': False},
                'resolution': {'defaultAddressId': 'addr-secret-1'},
            }}}
        elif payload['params']['name'] == 'get_cart':
            assert payload['params']['arguments'] == {'addressId': 'addr-secret-1'}
            result = {'content': [{'type': 'text', 'text': json.dumps({'success': True, 'data': {'items': []}})}]}
        else:
            raise AssertionError(f'Unexpected tool call: {payload}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    client = TestClient(create_production_app(config))
    resp = client.post('/internal/cart-probe', headers={'X-Telegram-Bot-Api-Secret-Token': 'probe-secret'})
    assert resp.status_code == 200
    body = resp.json()
    raw_text = json.dumps(body)

    assert body['called_get_addresses'] is True
    assert body['called_get_cart'] is True
    assert body['address_arg_used'] == 'addressId'
    assert 'addr-secret-1' not in raw_text
    assert 'Private Home' not in raw_text
    assert body['result']['contentTextJson'] is True
    assert body['result']['contentTextShape']['data']['items']['length'] == 0


def test_cart_probe_reports_rate_limit_without_leaking_error_details(local_test_dsn, monkeypatch):
    config = _settings(local_test_dsn)
    _seed_connection(config)

    def fake_open(_self, request, timeout):
        headers = email.message.Message()
        headers['Retry-After'] = '9'
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    client = TestClient(create_production_app(config))
    resp = client.post('/internal/cart-probe', headers={'X-Telegram-Bot-Api-Secret-Token': 'probe-secret'})
    assert resp.status_code == 200
    assert resp.json() == {'status': 'error', 'error_type': 'rate_limited', 'retry_after': 9}
