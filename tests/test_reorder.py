import io
import json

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
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import (
    json_response,
    make_cart_item,
    post_callback,
    post_text,
    swiggy_result,
)


def _make_product(spin_id, sku_id, name, pack, price, *, max_qty=None):
    variant = {
        'spinId': spin_id,
        'skuId': sku_id,
        'quantityDescription': pack,
        'price': {'offerPrice': price},
        'isInStockAndAvailable': True,
    }
    if max_qty is not None:
        variant['maxQuantity'] = max_qty
    return {'displayName': name, 'inStock': True, 'isAvail': True, 'variations': [variant]}


def _make_client(local_test_dsn):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', None, expires_at=2000000000))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app)


def _install_reorder_boundary(monkeypatch, *, groq_queue, orders, products_by_query, cart_sequence, on_update=None):
    calls = []
    idx = [0]
    cart_idx = [0]

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            obj = groq_queue[min(idx[0], len(groq_queue) - 1)]
            idx[0] += 1
            return json_response({'choices': [{'message': {'content': json.dumps(obj)}}]})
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
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'get_orders', 'update_cart')]},
                    payload['id'],
                )
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_orders':
                return swiggy_result({'structuredContent': {'orders': orders, 'hasMore': False}}, payload['id'])
            if name == 'get_addresses':
                return swiggy_result({'structuredContent': {
                    'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'search_products':
                q = args['query'].lower()
                return swiggy_result({'structuredContent': {
                    'products': products_by_query.get(q, []),
                    'similarProducts': [],
                }}, payload['id'])
            if name == 'get_cart':
                item = cart_sequence[min(cart_idx[0], len(cart_sequence) - 1)]
                cart_idx[0] += 1
                if isinstance(item, Exception):
                    raise item
                return swiggy_result({'structuredContent': item}, payload['id'])
            if name == 'update_cart':
                if on_update is not None:
                    return on_update(args, payload['id'])
                return swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_parse_reorder_preview_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'reorder_preview', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('reorder_preview')
    assert parse_interpretation(json.dumps({
        'intent': 'reorder_preview', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_reorder_preview_caps_at_three_writes_nothing_and_confirms_on_tap(local_test_dsn, monkeypatch):
    existing = make_cart_item('spin-curd', 'sku-curd', 'Curd', '400 g', 1, 35)
    after_cart = {
        'items': [existing, make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 2, 136)],
        'billBreakdown': {'lineItems': [], 'toPay': {'label': 'To Pay', 'value': '₹171'}},
    }
    calls = _install_reorder_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'reorder_preview', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': 'Could you clarify?', 'items': None},
        ],
        orders=[{
            'orderId': 'ORD-9',
            'items': [
                {'name': 'Amul Taaza 1L', 'quantity': 2},
                {'name': 'bread', 'quantity': 1},
                {'name': 'unicorn jam', 'quantity': 1},
                {'name': 'eggs', 'quantity': 1},
            ],
        }],
        products_by_query={
            'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
            'unicorn jam': [],
        },
        cart_sequence=[{'items': [existing]}, after_cart],
    )
    client = _make_client(local_test_dsn)
    body = post_text(client, 'reorder my last order', update_id=9001).json()

    assert 'Reorder preview (nothing added yet):' in body['text']
    assert 'Amul Taaza (1 L) × 2 — ₹68' in body['text']
    assert 'Multiple matches for "bread"' in body['text']
    assert 'Unavailable: "unicorn jam"' in body['text']
    assert '1 more item not included' in body['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    # Typing "yes" never adds.
    post_text(client, 'yes', update_id=9002)
    assert [name for name, _ in calls if name == 'update_cart'] == []

    # Button tap applies the single clear item in one batched update_cart preserving existing cart.
    btn_key = body['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert btn_key.startswith('ro_')
    assert post_callback(client, btn_key, update_id=9003, user_id=999).json() == {'ok': True}

    tap = post_callback(client, btn_key, update_id=9004, callback_id='cb-ro').json()
    assert 'Added Amul Taaza (1 L) × 2.' in tap['text']
    assert 'To Pay: ₹171' in tap['text']
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'selectedAddressId': 'addr-1',
        'items': [
            {'spinId': 'spin-curd', 'quantity': 1, 'skuId': 'sku-curd'},
            {'spinId': 'spin-milk', 'quantity': 2, 'skuId': 'sku-milk'},
        ],
    }]

    # Replaying the consumed button is rejected.
    replay = post_callback(client, btn_key, update_id=9005, callback_id='cb-ro2').json()
    assert 'expired' in replay['text'].lower()


def test_reorder_uncertain_write_never_retries(local_test_dsn, monkeypatch):
    def fail_write(_args, _rid):
        raise TimeoutError('lost')

    calls = _install_reorder_boundary(
        monkeypatch,
        groq_queue=[{'intent': 'reorder_preview', 'query': None, 'quantity': None, 'prompt': None, 'items': None}],
        orders=[{'orderId': 'ORD-10', 'items': [{'name': 'Amul Taaza 1L', 'quantity': 1}]}],
        products_by_query={'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)]},
        cart_sequence=[{'items': []}],
        on_update=fail_write,
    )
    client = _make_client(local_test_dsn)
    body = post_text(client, 'reorder my last order', update_id=9101).json()
    btn_key = body['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap = post_callback(client, btn_key, update_id=9102, callback_id='cb-ro').json()
    assert 'could not confirm' in tap['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_reorder_no_past_orders_and_all_unavailable(local_test_dsn, monkeypatch):
    _install_reorder_boundary(
        monkeypatch,
        groq_queue=[{'intent': 'reorder_preview', 'query': None, 'quantity': None, 'prompt': None, 'items': None}],
        orders=[],
        products_by_query={},
        cart_sequence=[{'items': []}],
    )
    client = _make_client(local_test_dsn)
    assert 'no past' in post_text(client, 'reorder my last order', update_id=9201).json()['text'].lower()

    _install_reorder_boundary(
        monkeypatch,
        groq_queue=[{'intent': 'reorder_preview', 'query': None, 'quantity': None, 'prompt': None, 'items': None}],
        orders=[{'orderId': 'ORD-11', 'items': [{'name': 'missing thing', 'quantity': 1}]}],
        products_by_query={'missing thing': []},
        cart_sequence=[{'items': []}],
    )
    body = post_text(client, 'reorder my last order', update_id=9202).json()
    assert 'reply_markup' not in body
    assert 'Unavailable: "missing thing"' in body['text']
