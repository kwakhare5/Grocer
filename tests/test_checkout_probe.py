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
        'GROCER_WEBHOOK_SECRET': 'secret-checkout-probe-123',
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


def _seed_connection(settings, *, expires_in=3600):
    store = ConfirmedConnections(
        settings['GROCER_DATABASE_URL'],
        settings['GROCER_ENCRYPTION_KEY'].encode('ascii'),
        int(settings['GROCER_TELEGRAM_USER_ID']),
    )
    store.save(
        int(settings['GROCER_TELEGRAM_USER_ID']),
        PendingConnection(
            access_token='tok-secret-checkout-999',
            refresh_token='refresh-secret-checkout-888',
            expires_at=int(time.time()) + expires_in,
        ),
    )
    return store


def _fake_swiggy_list_only(monkeypatch, tools):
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
            result = {'tools': tools}
        elif method == 'tools/call':
            tool_calls.append(payload['params']['name'])
            raise AssertionError(f"Probe must never call tools/call: {payload['params']['name']}")
        else:
            raise AssertionError(f'Unexpected MCP method: {method}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'))

    class FakeOpener:
        def open(self, request, timeout=15):
            return fake_open(self, request, timeout)

    monkeypatch.setattr(client_module, 'build_opener', lambda *_args, **_kwargs: FakeOpener())
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return tool_calls


def test_checkout_probe_disabled_when_hosted_mode_off():
    app = create_production_app({'GROCER_HOSTED_ENABLED': '0', 'GROCER_WEBHOOK_SECRET': 'secret-checkout-probe-123'})
    resp = TestClient(app).post(
        '/internal/checkout-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret-checkout-probe-123'},
    )
    assert resp.status_code == 404


def test_checkout_probe_rejects_missing_or_wrong_secret(local_test_dsn):
    app = create_production_app(_hosted_settings(local_test_dsn))
    client = TestClient(app)
    assert client.post('/internal/checkout-probe').status_code == 403
    assert client.post(
        '/internal/checkout-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'wrong-secret'},
    ).status_code == 403


def test_checkout_probe_reports_auth_required_without_connection(local_test_dsn):
    settings = _hosted_settings(local_test_dsn)
    app = create_production_app(settings)
    resp = TestClient(app).post(
        '/internal/checkout-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    assert resp.json() == {'status': 'error', 'error_type': 'auth_required'}


def test_checkout_probe_returns_redacted_schemas_without_calling_tools(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    calls = _fake_swiggy_list_only(monkeypatch, [
        {
            'name': 'get_payment_options',
            'description': 'Personal note 9876543210 addr-secret-111',
            'annotations': {'readOnlyHint': True, 'destructiveHint': False},
            'inputSchema': {
                'type': 'object',
                'required': ['addressId'],
                'additionalProperties': False,
                'properties': {
                    'addressId': {'type': 'string', 'default': 'addr-secret-111'},
                },
            },
        },
        {
            'name': 'checkout',
            'inputSchema': {
                'type': 'object',
                'required': ['paymentMethod'],
                'properties': {
                    'paymentMethod': {'type': 'string', 'enum': ['UPI', 'COD']},
                    'phoneNumber': {'type': 'string', 'enum': ['9876543210']},
                },
            },
        },
        {
            'name': 'check_payment_status',
            'annotations': {'readOnlyHint': True},
            'inputSchema': {
                'type': 'object',
                'required': ['orderId'],
                'properties': {'orderId': {'type': 'string'}},
            },
        },
        {
            'name': 'confirm_order',
            'inputSchema': {
                'type': 'object',
                'required': ['orderId'],
                'properties': {'orderId': {'type': 'string'}},
            },
        },
        {'name': 'search_products', 'inputSchema': {'type': 'object'}},
    ])
    app = create_production_app(settings)
    resp = TestClient(app).post(
        '/internal/checkout-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert calls == []
    assert body['status'] == 'ok'
    assert body['tools_called'] is False
    assert body['checkout_called'] is False
    assert body['confirm_order_called'] is False
    assert body['total_tools_advertised'] == 5

    pay_opts = body['schemas']['get_payment_options']
    assert pay_opts['present'] is True
    assert pay_opts['annotations'] == {'readOnlyHint': True, 'destructiveHint': False}
    assert pay_opts['inputSchema']['required'] == ['addressId']
    assert pay_opts['inputSchema']['properties']['addressId'] == {'type': 'string'}

    checkout = body['schemas']['checkout']
    assert checkout['inputSchema']['properties']['paymentMethod']['enum'] == ['UPI', 'COD']
    assert 'enum' not in checkout['inputSchema']['properties']['phoneNumber']
    assert checkout['inputSchema']['properties']['phoneNumber']['enumCount'] == 1

    assert body['schemas']['check_payment_status']['present'] is True
    assert body['schemas']['confirm_order']['present'] is True

    serialized = json.dumps(body)
    for forbidden in (
        '9876543210',
        'addr-secret-111',
        'tok-secret-checkout-999',
        'refresh-secret-checkout-888',
        'Personal note',
    ):
        assert forbidden not in serialized
