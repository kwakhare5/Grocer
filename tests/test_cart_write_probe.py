import io
import json
import time
from secrets import randbits

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.pending_connection import PendingConnection
from app.production import create_production_app


def _hosted_settings(dsn):
    return {
        'GROCER_HOSTED_ENABLED': '1',
        'GROCER_WEBHOOK_SECRET': 'secret-probe-token-123',
        'GROCER_DATABASE_URL': dsn,
        'GROCER_ENCRYPTION_KEY': Fernet.generate_key().decode('ascii'),
        'GROCER_TELEGRAM_USER_ID': str(randbits(31) + 1),
        'GROCER_CLIENT_ID': 'swiggy-mcp',
        'GROCER_CALLBACK_URL': 'https://grocerr.vercel.app/',
        'GROCER_REGISTERED_CALLBACK_URL': 'https://grocerr.vercel.app/',
        'GROCER_BOT_USERNAME': 'Grocerr_bot',
        'GROCER_TELEGRAM_TOKEN': '12345:synthetic-bot-token',
        'GROQ_API_KEY': 'gsk_synthetic_key_for_tests',
        'GROCER_CALLBACK_VERIFIED': '1',
        'GROCER_LOGGING_VERIFIED': '1',
        'GROCER_SINGLE_PROCESS': '1',
        'WEB_CONCURRENCY': '1',
        'LIVE_CHECKOUT_ENABLED': 'false',
    }


def _seed_connection(settings, *, token='tok-secret-value-999'):
    store = ConfirmedConnections(
        settings['GROCER_DATABASE_URL'],
        settings['GROCER_ENCRYPTION_KEY'].encode('ascii'),
        int(settings['GROCER_TELEGRAM_USER_ID']),
    )
    store.save(
        int(settings['GROCER_TELEGRAM_USER_ID']),
        PendingConnection(
            access_token=token,
            refresh_token='refresh-secret-888',
            expires_at=int(time.time()) + 3600,
        ),
    )
    return store


def _fake_swiggy_for_probe(monkeypatch, *, tools=None, addresses=None, search_result=None):
    tool_calls = []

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
            result = {'tools': tools if tools is not None else [
                {'name': 'get_addresses', 'inputSchema': {'type': 'object', 'properties': {}}},
                {'name': 'search_products', 'inputSchema': {'type': 'object', 'properties': {}}},
                {'name': 'get_cart', 'inputSchema': {'type': 'object', 'properties': {}}},
                {
                    'name': 'update_cart',
                    'description': 'SECRET-DESCRIPTION-SHOULD-NOT-LEAK',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'selectedAddressId': {
                                'type': 'string',
                                'description': 'addr-secret-desc',
                                'default': 'addr-default-secret',
                            },
                            'items': {
                                'type': 'array',
                                'items': {
                                    'type': 'object',
                                    'properties': {
                                        'spinId': {'type': 'string', 'example': 'spin-example-secret'},
                                        'skuId': {'type': 'string'},
                                        'quantity': {'type': 'integer', 'enum': [1, 2, 3]},
                                    },
                                    'required': ['spinId', 'quantity'],
                                    'additionalProperties': False,
                                },
                            },
                        },
                        'required': ['items'],
                    },
                },
                {
                    'name': 'clear_cart',
                    'inputSchema': {'type': 'object', 'properties': {}, 'required': []},
                },
            ]}
        elif method == 'tools/call':
            name = payload['params']['name']
            tool_calls.append((name, payload['params'].get('arguments')))
            if name == 'get_addresses':
                result = {'structuredContent': addresses if addresses is not None else {
                    'addresses': [{'id': 'addr-secret-111', 'addressLine': '12 Secret Street, Pune'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-secret-111'},
                }}
            elif name == 'search_products':
                result = search_result if search_result is not None else {
                    'structuredContent': {
                        'products': [{
                            'productId': 'prod-secret-777',
                            'displayName': 'Amul Taaza Milk SECRET-NAME',
                            'inStock': True,
                            'isAvail': True,
                            'variations': [{
                                'spinId': 'spin-secret-222',
                                'skuId': 'sku-secret-333',
                                'quantityDescription': '500 ml',
                                'isInStockAndAvailable': True,
                                'maxQuantity': 6,
                                'price': {'mrp': 30, 'offerPrice': 28},
                            }],
                        }],
                    },
                }
            else:
                raise AssertionError(f'Unexpected write tool call: {name}')
        else:
            raise AssertionError(f'Unexpected method: {method}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return tool_calls


def test_probe_rejects_missing_and_wrong_secret(local_test_dsn):
    app = create_production_app(_hosted_settings(local_test_dsn))
    client = TestClient(app)

    assert client.post('/internal/cart-write-probe').status_code == 403
    assert client.post(
        '/internal/cart-write-probe',
        headers={'x-telegram-bot-api-secret-token': 'wrong-secret'},
    ).status_code == 403


def test_probe_not_registered_when_hosted_disabled():
    app = create_production_app({
        'GROCER_HOSTED_ENABLED': '0',
        'GROCER_WEBHOOK_SECRET': 'secret-probe-token-123',
    })
    client = TestClient(app)
    resp = client.post(
        '/internal/cart-write-probe',
        headers={'x-telegram-bot-api-secret-token': 'secret-probe-token-123'},
    )
    assert resp.status_code == 404


def test_probe_redacts_schemas_and_search_result_with_zero_writes(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    calls = _fake_swiggy_for_probe(monkeypatch)
    client = TestClient(create_production_app(settings))

    resp = client.post(
        '/internal/cart-write-probe',
        headers={'x-telegram-bot-api-secret-token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    body = resp.json()
    raw_text = json.dumps(body)

    assert body['status'] == 'ok'
    assert body['write_tools_called'] is False
    assert body['advertised_cart_tools'] == ['clear_cart', 'get_cart', 'update_cart']
    assert [name for name, _args in calls] == ['get_addresses', 'search_products']

    update_schema = body['tools']['update_cart']
    assert update_schema['required'] == ['items']
    assert update_schema['properties']['selectedAddressId'] == {'type': 'string'}
    assert update_schema['properties']['items'] == {
        'type': 'array',
        'items': {
            'type': 'object',
            'properties': {
                'spinId': {'type': 'string'},
                'skuId': {'type': 'string'},
                'quantity': {'type': 'integer'},
            },
            'required': ['spinId', 'quantity'],
            'additionalProperties': False,
        },
    }
    assert body['tools']['clear_cart'] == {'type': 'object', 'properties': {}, 'required': []}

    product_shape = body['search_products_result']['structuredContentShape']['products']
    assert product_shape['type'] == 'list'
    assert product_shape['length'] == 1
    variant_shape = product_shape['item']['variations']['item']
    assert variant_shape == {
        'spinId': 'str',
        'skuId': 'str',
        'quantityDescription': 'str',
        'isInStockAndAvailable': 'bool',
        'maxQuantity': 'int',
        'price': {'mrp': 'int', 'offerPrice': 'int'},
    }

    for secret in (
        'tok-secret-value-999',
        'refresh-secret-888',
        'addr-secret-111',
        '12 Secret Street',
        'prod-secret-777',
        'SECRET-NAME',
        'spin-secret-222',
        'sku-secret-333',
        'SECRET-DESCRIPTION',
        'addr-secret-desc',
        'addr-default-secret',
        'spin-example-secret',
    ):
        assert secret not in raw_text


def test_probe_handles_missing_connection_and_no_addresses(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    client = TestClient(create_production_app(settings))
    resp = client.post(
        '/internal/cart-write-probe',
        headers={'x-telegram-bot-api-secret-token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    assert resp.json() == {'status': 'error', 'error_type': 'auth_required'}

    _seed_connection(settings)
    calls = _fake_swiggy_for_probe(monkeypatch, addresses={
        'addresses': [],
        'pagination': {'total': 0, 'hasMore': False},
        'resolution': {'defaultAddressId': None},
    })
    resp = client.post(
        '/internal/cart-write-probe',
        headers={'x-telegram-bot-api-secret-token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body['status'] == 'ok'
    assert body['write_tools_called'] is False
    assert body['called_search_products'] is False
    assert body['reason'] == 'no_saved_addresses'
    assert [name for name, _args in calls] == ['get_addresses']
