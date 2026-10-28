import email.message
import io
import json
from urllib.error import HTTPError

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
from tests.cart_fakes import json_response, post_text, swiggy_result


def _make_client(local_test_dsn, *, token='tok', expires_at=2000000000):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    if token is not None:
        store.save(user_id, PendingConnection(token, None, expires_at=expires_at))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app)


def _install_orders_boundary(monkeypatch, orders_fn):
    calls = []

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return json_response({'choices': [{'message': {'content': json.dumps({
                'intent': 'order_history', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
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
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'get_orders')]},
                    payload['id'],
                )
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_orders':
                result = orders_fn()
                if isinstance(result, Exception):
                    raise result
                return swiggy_result(result, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_parse_order_history_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'order_history', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('order_history')
    assert parse_interpretation(json.dumps({
        'intent': 'order_history', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_read_only_client_allowlists_get_orders_and_blocks_writes():
    client = InstamartClient('tok')
    for blocked in ('create_address', 'delete_address', 'report_error', 'update_cart', 'clear_cart', 'checkout', 'confirm_order'):
        with pytest.raises(ValueError):
            client.raw_call(blocked, {})


def test_order_history_formats_latest_three_and_hides_personal_fields(local_test_dsn, monkeypatch):
    orders = [
        {
            'orderId': 'ORD-1',
            'orderStatus': 'DELIVERED',
            'orderTime': '2026-12-20 18:10',
            'orderTotal': 245,
            'deliveryAddress': '12 Secret Street, Pune',
            'customerPhone': '9876543210',
            'customerName': 'Karan Secret',
            'items': [{'name': 'Amul Taaza Milk', 'quantity': 2}, {'name': 'Brown Bread', 'quantity': 1}],
        },
        {
            'orderId': 'ORD-2',
            'status': 'CANCELLED',
            'total': '₹110',
            'items': [{'itemName': 'Curd', 'qty': 1}],
        },
        {'orderId': 'ORD-3'},
        {'orderId': 'ORD-4', 'status': 'DELIVERED', 'total': 999},
    ]
    calls = _install_orders_boundary(
        monkeypatch,
        lambda: {'structuredContent': {'orders': orders, 'hasMore': True}},
    )
    resp = post_text(_make_client(local_test_dsn), 'show my orders', update_id=7001)
    assert resp.status_code == 200
    text = resp.json()['text']
    assert calls == [('get_orders', {'count': 3})]
    assert 'Your recent Swiggy Instamart orders (3):' in text
    assert '1. DELIVERED (2026-12-20 18:10) — ₹245' in text
    assert 'Amul Taaza Milk × 2, Brown Bread × 1' in text
    assert '2. CANCELLED — ₹110' in text
    assert 'Curd × 1' in text
    assert '3. Order details unavailable' in text
    assert '999' not in text
    for secret in ('12 Secret Street', 'Pune', '9876543210', 'Karan Secret', 'ORD-1'):
        assert secret not in text


def test_order_history_empty_error_expired_and_rate_limit(local_test_dsn, monkeypatch):
    _install_orders_boundary(monkeypatch, lambda: {'structuredContent': {'orders': [], 'hasMore': False}})
    client = _make_client(local_test_dsn)
    assert post_text(client, 'show my orders', update_id=7101).json()['text'] == 'You have no past Swiggy Instamart orders.'

    _install_orders_boundary(monkeypatch, lambda: {'isError': True})
    err_text = post_text(client, 'show my orders', update_id=7102).json()['text']
    assert err_text == 'Could not load your order history right now. Please try again.'
    assert 'no past' not in err_text.lower()

    headers = email.message.Message()
    headers['Retry-After'] = '15'
    _install_orders_boundary(
        monkeypatch,
        lambda: HTTPError('https://mcp.swiggy.com/im', 429, 'Too Many Requests', headers, None),
    )
    assert '15 seconds' in post_text(client, 'show my orders', update_id=7103).json()['text']

    expired_client = _make_client(local_test_dsn, token='old', expires_at=1)
    assert post_text(expired_client, 'show my orders', update_id=7104).json()['text'] == 'Please sign in to Swiggy again.'
