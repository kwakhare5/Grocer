import io
import json
import time
from secrets import randbits

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.instamart_client import InstamartClient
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


def _seed_connection(settings, *, expires_in=3600):
    store = ConfirmedConnections(
        settings['GROCER_DATABASE_URL'],
        settings['GROCER_ENCRYPTION_KEY'].encode('ascii'),
        int(settings['GROCER_TELEGRAM_USER_ID']),
    )
    store.save(
        int(settings['GROCER_TELEGRAM_USER_ID']),
        PendingConnection(
            access_token='tok-secret-value-999',
            refresh_token='refresh-secret-888',
            expires_at=int(time.time()) + expires_in,
        ),
    )
    return store


def _fake_swiggy(monkeypatch, *, addresses_payload, orders_recent_payload, orders_active_payload, delivery_payload=None, track_payload=None):
    tool_calls = []
    tools = [
        'get_addresses',
        'search_products',
        'get_cart',
        'get_orders',
        'get_delivery_status',
        'track_order',
        'update_cart',
        'report_error',
    ]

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
            result = {'tools': [{'name': name} for name in tools]}
        elif method == 'tools/call':
            name = payload['params']['name']
            args = payload['params'].get('arguments', {})
            tool_calls.append((name, args))
            if name == 'get_addresses':
                result = addresses_payload
            elif name == 'get_orders':
                result = orders_active_payload if args.get('activeOnly') else orders_recent_payload
            elif name == 'get_delivery_status':
                result = delivery_payload or {'structuredContent': {'status': 'ON_THE_WAY', 'eta': '12 mins'}}
            elif name == 'track_order':
                result = track_payload or {'structuredContent': {'riderName': 'Secret Rider', 'etaMinutes': 12}}
            else:
                raise AssertionError(f'Forbidden probe call: {name}')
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


def test_part2_probe_disabled_when_hosted_mode_off():
    app = create_production_app({'GROCER_HOSTED_ENABLED': '0', 'GROCER_WEBHOOK_SECRET': 'secret-probe-token-123'})
    client = TestClient(app)
    resp = client.post(
        '/internal/part2-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret-probe-token-123'},
    )
    assert resp.status_code == 404


def test_part2_probe_rejects_missing_or_wrong_secret(local_test_dsn):
    app = create_production_app(_hosted_settings(local_test_dsn))
    client = TestClient(app)
    assert client.post('/internal/part2-probe').status_code == 403
    assert client.post(
        '/internal/part2-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'wrong-secret'},
    ).status_code == 403


def test_raw_call_keeps_part2_tools_blocked_and_probe_blocks_writes():
    client = InstamartClient('tok')
    for tool in ('get_orders', 'get_delivery_status', 'track_order'):
        with pytest.raises(ValueError):
            client.raw_call(tool, {})
    for tool in ('update_cart', 'clear_cart', 'create_address', 'delete_address', 'report_error', 'checkout'):
        with pytest.raises(ValueError):
            client.raw_probe_read(tool, {})


def test_part2_probe_redacts_all_personal_values_and_calls_tracking(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    calls = _fake_swiggy(
        monkeypatch,
        addresses_payload={'structuredContent': {
            'addresses': [{
                'id': 'addr-secret-111',
                'addressLine': '12 Secret Street, Pune',
                'lat': 18.5204,
                'lng': 73.8567,
                'mobile': '9876543210',
            }],
        }},
        orders_recent_payload={'structuredContent': {
            'orders': [{
                'orderId': 'ORD-SECRET-555',
                'total': 420,
                'status': 'DELIVERED',
                'items': [{'name': 'Secret Milk', 'quantity': 2}],
            }],
        }},
        orders_active_payload={'structuredContent': {
            'orders': [{
                'orderId': 'ORD-ACTIVE-777',
                'total': 180,
                'status': 'OUT_FOR_DELIVERY',
            }],
        }},
    )
    app = create_production_app(settings)
    resp = TestClient(app).post(
        '/internal/part2-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body['status'] == 'ok'
    assert body['writes_called'] is False
    assert body['report_error_called'] is False
    assert body['hasAddressId'] is True
    assert body['hasLatLng'] is True
    assert body['addressCount'] == 1
    assert body['recentOrderCount'] == 1
    assert body['activeOrderCount'] == 1
    assert body['targetOrderSource'] == 'active'
    assert body['get_delivery_status']['status'] == 'ok'
    assert body['track_order']['status'] == 'ok'

    assert [name for name, _ in calls] == [
        'get_addresses',
        'get_orders',
        'get_orders',
        'get_delivery_status',
        'track_order',
    ]

    serialized = json.dumps(body)
    for forbidden in (
        'addr-secret-111',
        '12 Secret Street',
        'Pune',
        '18.5204',
        '73.8567',
        '9876543210',
        'ORD-SECRET-555',
        'ORD-ACTIVE-777',
        'Secret Milk',
        'Secret Rider',
        '420',
        '180',
        'tok-secret-value-999',
        'refresh-secret-888',
    ):
        assert forbidden not in serialized


def test_part2_probe_skips_track_order_when_no_coordinates_and_falls_back_to_recent(local_test_dsn, monkeypatch):
    settings = _hosted_settings(local_test_dsn)
    _seed_connection(settings)
    calls = _fake_swiggy(
        monkeypatch,
        addresses_payload={'structuredContent': {
            'addresses': [{'id': 'addr-no-coord', 'addressLine': 'No Coords Lane'}],
        }},
        orders_recent_payload={'content': [{'type': 'text', 'text': json.dumps({
            'success': True,
            'data': {'orders': [{'order_id': 'ORD-RECENT-1', 'status': 'DELIVERED'}]},
        })}]},
        orders_active_payload={'structuredContent': {'orders': []}},
    )
    app = create_production_app(settings)
    resp = TestClient(app).post(
        '/internal/part2-probe',
        headers={'X-Telegram-Bot-Api-Secret-Token': settings['GROCER_WEBHOOK_SECRET']},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body['hasAddressId'] is True
    assert body['hasLatLng'] is False
    assert body['activeOrderCount'] == 0
    assert body['recentOrderCount'] == 1
    assert body['targetOrderSource'] == 'recent'
    assert body['get_delivery_status']['status'] == 'ok'
    assert body['track_order'] == {'status': 'skipped', 'reason': 'missing_order_or_lat_lng'}
    assert [name for name, _ in calls] == ['get_addresses', 'get_orders', 'get_orders', 'get_delivery_status']
    assert 'ORD-RECENT-1' not in json.dumps(body)
    assert 'addr-no-coord' not in json.dumps(body)
