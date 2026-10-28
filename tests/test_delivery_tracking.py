import io
import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import (
    GROQ_URL,
    GroqInterpreter,
    Interpretation,
    parse_interpretation,
)
from app.instamart_client import InstamartClient
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import json_response, post_callback, post_text, swiggy_result


def _make_client(local_test_dsn, *, token='tok', expires_at=2000000000):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    if token is not None:
        store.save(user_id, PendingConnection(token, None, expires_at=expires_at))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app)


def _install_tracking_boundary(monkeypatch, *, active_orders, recent_orders=None, status_payload=None):
    calls = []

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return json_response({'choices': [{'message': {'content': json.dumps({
                'intent': 'order_track', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
            })}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
            client_module._LAST_CALL = 0.0
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            if method == 'notifications/initialized':
                resp = io.BytesIO(b'')
                resp.status = 202
                return resp
            if method == 'initialize':
                return swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                return swiggy_result(
                    {'tools': [{'name': n} for n in ('get_addresses', 'get_orders', 'get_delivery_status', 'track_order')]},
                    payload['id'],
                )
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_orders':
                orders = active_orders if args.get('activeOnly') else (recent_orders if recent_orders is not None else [])
                return swiggy_result({'structuredContent': {'orders': orders, 'hasMore': False}}, payload['id'])
            if name == 'get_addresses':
                return swiggy_result({'structuredContent': {
                    'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'get_delivery_status':
                if isinstance(status_payload, Exception):
                    raise status_payload
                return swiggy_result(status_payload or {'structuredContent': {'deliveryStatus': 'ON_THE_WAY', 'etaMinutes': 11}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_parse_order_track_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'order_track', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('order_track')
    assert parse_interpretation(json.dumps({
        'intent': 'order_track', 'query': 'ORD-1', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_track_order_stays_outside_read_only_allowlist():
    client = InstamartClient('tok')
    with pytest.raises(ValueError):
        client.raw_call('track_order', {'orderId': '1', 'lat': 1, 'lng': 2})


def test_track_single_active_order_returns_verified_status(local_test_dsn, monkeypatch):
    calls = _install_tracking_boundary(
        monkeypatch,
        active_orders=[{'orderId': 'ORD-100', 'status': 'PACKING'}],
        status_payload={'structuredContent': {
            'deliveryStatus': 'ON_THE_WAY',
            'etaMinutes': 11,
            'message': 'Partner is nearby',
            'riderPhone': '9876543210',
        }},
    )
    resp = post_text(_make_client(local_test_dsn), 'track my order', update_id=8001)
    assert resp.status_code == 200
    text = resp.json()['text']
    assert 'Delivery status: ON_THE_WAY' in text
    assert 'ETA: 11 min' in text
    assert 'Partner is nearby' in text
    assert '9876543210' not in text
    assert 'ORD-100' not in text
    assert ('get_delivery_status', {'orderId': 'ORD-100', 'addressId': 'addr-1'}) in calls


def test_track_missing_eta_and_status_never_invented(local_test_dsn, monkeypatch):
    _install_tracking_boundary(
        monkeypatch,
        active_orders=[{'orderId': 'ORD-101'}],
        status_payload={'structuredContent': {'status': 'PREPARING'}},
    )
    text = post_text(_make_client(local_test_dsn), 'where is my delivery?', update_id=8002).json()['text']
    assert 'Delivery status: PREPARING' in text
    assert 'ETA: not returned by Swiggy.' in text


def test_track_zero_active_orders_is_honest_with_optional_latest(local_test_dsn, monkeypatch):
    _install_tracking_boundary(monkeypatch, active_orders=[], recent_orders=[])
    client = _make_client(local_test_dsn)
    assert post_text(client, 'track my order', update_id=8010).json()['text'] == (
        'You have no active Swiggy Instamart delivery right now.'
    )

    _install_tracking_boundary(
        monkeypatch,
        active_orders=[],
        recent_orders=[{'orderId': 'ORD-OLD', 'status': 'DELIVERED', 'total': 220}],
    )
    text = post_text(client, 'track my order', update_id=8011).json()['text']
    assert 'no active' in text.lower()
    assert 'DELIVERED' in text
    assert 'ORD-OLD' not in text


def test_track_multiple_active_orders_shows_to_buttons_and_checks_replay(local_test_dsn, monkeypatch):
    calls = _install_tracking_boundary(
        monkeypatch,
        active_orders=[
            {'orderId': 'ORD-A', 'status': 'PACKING'},
            {'orderId': 'ORD-B', 'status': 'OUT_FOR_DELIVERY'},
        ],
    )
    client = _make_client(local_test_dsn)
    body = post_text(client, 'track my order', update_id=8020).json()
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 2
    btn_a = rows[0][0]['callback_data']
    btn_b = rows[1][0]['callback_data']
    assert btn_a.startswith('to_')
    assert 'ORD-A' not in body['text']
    assert 'ORD-A' not in rows[0][0]['text']

    assert post_callback(client, btn_b, update_id=8021, user_id=999).json() == {'ok': True}

    tap = post_callback(client, btn_b, update_id=8022, callback_id='cb-to').json()
    assert 'Delivery status: ON_THE_WAY' in tap['text']
    assert ('get_delivery_status', {'orderId': 'ORD-B', 'addressId': 'addr-1'}) in calls

    replay = post_callback(client, btn_a, update_id=8023, callback_id='cb-to2').json()
    assert 'expired' in replay['text'].lower()
