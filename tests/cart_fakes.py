"""Shared synthetic HTTP and Telegram helpers for cart test suites."""

import io
import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.http_fakes import patch_https_pool


def json_response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


def swiggy_result(payload, request_id):
    return json_response({'jsonrpc': '2.0', 'id': request_id, 'result': payload})


def post_text(client, text, *, update_id=3001, user_id=42):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={
            'update_id': update_id,
            'message': {
                'from': {'id': user_id},
                'chat': {'id': user_id, 'type': 'private'},
                'text': text,
            },
        },
    )


def post_callback(client, data, *, update_id=3002, user_id=42, callback_id='cb-1'):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={
            'update_id': update_id,
            'callback_query': {
                'id': callback_id,
                'data': data,
                'from': {'id': user_id},
                'message': {'chat': {'id': user_id, 'type': 'private'}},
            },
        },
    )


def make_cart_item(spin_id, sku_id, name, variant, qty, price):
    return {
        'spinId': spin_id,
        'skuId': sku_id,
        'itemName': name,
        'itemVariant': variant,
        'quantity': qty,
        'discountedFinalPrice': price,
        'isInStockAndAvailable': True,
    }


def make_cart_client(local_test_dsn, *, token='tok', expires_at=2000000000):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    if token is not None:
        store.save(user_id, PendingConnection(token, None, expires_at=expires_at))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app), store


def install_cart_boundary(
    monkeypatch,
    *,
    groq_obj,
    addresses=None,
    products=None,
    similar_products=None,
    cart_sequence=None,
    on_update=None,
    on_clear=None,
    forbid_search=False,
    tools=None,
):
    calls = []
    carts = list(cart_sequence) if cart_sequence is not None else [{'items': []}]
    cart_index = [0]
    tool_list = tools if tools is not None else [
        'get_addresses',
        'search_products',
        'get_cart',
        'update_cart',
        'clear_cart',
    ]

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return json_response({'choices': [{'message': {'content': json.dumps(groq_obj)}}]})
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
                return swiggy_result({'tools': [{'name': name} for name in tool_list]}, payload['id'])
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_addresses':
                return swiggy_result({'structuredContent': addresses if addresses is not None else {
                    'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'search_products':
                if forbid_search:
                    raise AssertionError('Unexpected search_products call')
                return swiggy_result({'structuredContent': {
                    'products': products if products is not None else [],
                    'similarProducts': similar_products if similar_products is not None else [],
                }}, payload['id'])
            if name == 'get_cart':
                item = carts[min(cart_index[0], len(carts) - 1)]
                cart_index[0] += 1
                if isinstance(item, Exception):
                    raise item
                return swiggy_result({'structuredContent': item}, payload['id'])
            if name == 'update_cart':
                if on_update is not None:
                    return on_update(args, payload['id'])
                return swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
            if name == 'clear_cart':
                if on_clear is not None:
                    return on_clear(args, payload['id'])
                return swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls
