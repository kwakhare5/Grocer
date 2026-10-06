import io
import json
import time
from secrets import randbits
from urllib.error import HTTPError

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


def _seed_connection(settings, *, token='tok-secret-value-999', expires_in=3600):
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
            expires_at=int(time.time()) + expires_in,
        ),
    )
    return store


def _fake_swiggy(monkeypatch, *, tools=None, error=None):
    methods = []
    tool_calls = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data)
        method = payload['method']
        methods.append(method)
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            if error is not None:
                raise error
            result = {'tools': tools if tools is not None else [
                {
                    'name': 'get_orders',
                    'description': 'PRIVATE-DESC-9876543210',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'limit': {
                                'type': 'integer',
                                'description': 'Karan Pune Flat 42',
                                'default': 5,
                                'example': 99,
                            },
                            'status': {'type': ['string', 'null'], 'enum': ['SECRET_ENUM_VALUE']},
                            'unsafe-key!': {'type': 'string'},
                        },
                        'required': ['limit'],
                        'additionalProperties': False,
                    },
                },
                {
                    'name': 'get_addresses',
                    'inputSchema': {'type': 'object', 'properties': {}, 'required': []},
                },
                {
                    'name': 'update_cart',
                    'inputSchema': {
                        'type': 'object',
                        'properties': {
                            'items': {
                                'type': 'array',
                                'items': {
                                    'type': 'object',
                                    'properties': {
                                        'spinId': {'type': 'string', 'example': 'spin-secret-111'},
                                        'quantity': {'type': 'integer'},
                                    },
                                    'required': ['spinId', 'quantity'],
                                },
                            },
                        },
                        'required': ['items'],
                    },
                },
                {
                    'name': 'bad tool name!',
                    'inputSchema': {'type': 'object', 'properties': {}},
                },
            ]}
        elif method == 'tools/call':
            tool_calls.append(payload['params'].get('name'))
            raise AssertionError('Probe must never execute tools/call')
        else:
            raise AssertionError(f'Unexpected MCP method: {method}')
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'))

    class FakeOpener:
        def open(self, request, timeout=15):
            return fake_open(self, request, timeout)

    monkeypatch.setattr(client_module, 'build_opener', lambda *_args, **_kwargs: FakeOpener())
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    return methods, tool_calls


def test_phase5_probe_disabled_when_hosted_mode_off():
    app = create_production_app({'GROCER_HOSTED_ENABLED': '0', 'GROCER_WEBHOOK_SECRET': 'secret-probe-token-123'})
    client = TestClient(app)
    response = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret-probe-token-123'},
    )
    assert response.status_code == 404


def test_phase5_probe_rejects_missing_or_wrong_secret(local_test_dsn):
    settings = _hosted_settings(local_test_dsn)
    app = create_production_app(settings)
    client = TestClient(app)
    assert client.post('/internal/phase5-probe').status_code == 403
    assert client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'wrong-secret'},
    ).status_code == 403


def test_phase5_probe_lists_redacted_tools_with_zero_tool_calls(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    methods, tool_calls = _fake_swiggy(monkeypatch)
    app = create_production_app(settings)
    client = TestClient(app)

    response = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert response.status_code == 200
    body = response.json()
    assert body['status'] == 'ok'
    assert body['tools_called'] is False
    assert body['tool_count'] == 4
    assert tool_calls == []
    assert 'tools/call' not in methods

    names = [entry['name'] for entry in body['tools']]
    assert names == ['<redacted_tool>', 'get_addresses', 'get_orders', 'update_cart']

    orders = next(entry for entry in body['tools'] if entry['name'] == 'get_orders')
    assert orders['inputSchema'] == {
        'type': 'object',
        'properties': {
            'limit': {'type': 'integer'},
            'status': {'type': ['string', 'null']},
            '<redacted_key>': {'type': 'string'},
        },
        'required': ['limit'],
        'additionalProperties': False,
    }

    serialized = json.dumps(body)
    for forbidden in (
        'PRIVATE-DESC-9876543210',
        'Karan',
        'Pune',
        'Flat 42',
        'SECRET_ENUM_VALUE',
        'spin-secret-111',
        'tok-secret-value-999',
        'refresh-secret-888',
        'unsafe-key!',
        'bad tool name!',
    ):
        assert forbidden not in serialized


def test_phase5_probe_reports_auth_required_when_missing_or_expired(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    methods, tool_calls = _fake_swiggy(monkeypatch)
    app = create_production_app(settings)
    client = TestClient(app)

    missing = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert missing.status_code == 200
    assert missing.json() == {'status': 'error', 'error_type': 'auth_required'}
    assert methods == []
    assert tool_calls == []

    _seed_connection(settings, expires_in=30)
    expired = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert expired.status_code == 200
    assert expired.json() == {'status': 'error', 'error_type': 'auth_required'}
    assert methods == []


def test_phase5_probe_reports_rate_limit_and_swiggy_errors(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    rate_limit = HTTPError(
        'https://mcp.swiggy.com/im',
        429,
        'Too Many Requests',
        hdrs={'Retry-After': '12'},
        fp=io.BytesIO(b''),
    )
    _fake_swiggy(monkeypatch, error=rate_limit)
    app = create_production_app(settings)
    client = TestClient(app)

    resp = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    assert resp.json() == {'status': 'error', 'error_type': 'rate_limited', 'retry_after': 12}

    server_err = HTTPError(
        'https://mcp.swiggy.com/im',
        502,
        'Bad Gateway',
        hdrs={},
        fp=io.BytesIO(b''),
    )
    _fake_swiggy(monkeypatch, error=server_err)
    resp2 = client.post(
        '/internal/phase5-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp2.status_code == 200
    assert resp2.json() == {'status': 'error', 'error_type': 'swiggy_error', 'http_status': 502}
