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


def _json_response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


def _swiggy_result(payload, request_id):
    return _json_response({'jsonrpc': '2.0', 'id': request_id, 'result': payload})


def _post_text(client, text, *, update_id=6001, user_id=42):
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


def _post_callback(client, data, *, update_id=6002, user_id=42):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={
            'update_id': update_id,
            'callback_query': {
                'id': 'cb-r',
                'data': data,
                'from': {'id': user_id},
                'message': {'chat': {'id': user_id, 'type': 'private'}},
            },
        },
    )


def _item(spin_id, sku_id, name, variant, qty, price):
    return {
        'spinId': spin_id,
        'skuId': sku_id,
        'itemName': name,
        'itemVariant': variant,
        'quantity': qty,
        'discountedFinalPrice': price,
        'isInStockAndAvailable': True,
    }


def _cart(items, *, to_pay='₹100'):
    if not items:
        return {'items': []}
    return {
        'items': items,
        'billBreakdown': {
            'lineItems': [{'label': 'Item Total', 'value': to_pay, 'note': ''}],
            'toPay': {'label': 'To Pay', 'value': to_pay},
        },
    }


def _client(local_test_dsn):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', None, expires_at=2000000000))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app)


def _install_boundary(monkeypatch, *, groq_obj, cart_sequence, on_update=None):
    calls = []
    idx = [0]

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return _json_response({'choices': [{'message': {'content': json.dumps(groq_obj)}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
            client_module._LAST_CALL = 0.0
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            if method == 'notifications/initialized':
                resp = io.BytesIO(b'')
                resp.status = 202
                return resp
            if method == 'initialize':
                return _swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                return _swiggy_result({'tools': [
                    {'name': 'get_addresses'},
                    {'name': 'search_products'},
                    {'name': 'get_cart'},
                    {'name': 'update_cart'},
                    {'name': 'clear_cart'},
                ]}, payload['id'])
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_cart':
                item = cart_sequence[min(idx[0], len(cart_sequence) - 1)]
                idx[0] += 1
                if isinstance(item, Exception):
                    raise item
                return _swiggy_result({'structuredContent': item}, payload['id'])
            if name == 'update_cart':
                if on_update is not None:
                    return on_update(args, payload['id'])
                return _swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
            if name == 'search_products':
                raise AssertionError('Remove must match current cart without calling search_products')
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_parse_cart_remove_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None,
    })) == Interpretation('cart_remove', query='milk', quantity=None)
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 2, 'prompt': None,
    })) == Interpretation('cart_remove', query='milk', quantity=2)
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 0, 'prompt': None,
    })).kind == 'clarify'
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 1.5, 'prompt': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': True, 'prompt': None,
    })) == Interpretation('provider_error')


def test_remove_partial_and_full_line_preserve_other_items(local_test_dsn, monkeypatch):
    bread = _item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)
    milk3 = _item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 3, 210)
    milk2 = _item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 2, 140)
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': 1, 'prompt': None},
        cart_sequence=[_cart([bread, milk3]), _cart([bread, milk2], to_pay='₹185')],
    )
    client = _client(local_test_dsn)
    r1 = _post_text(client, 'remove 1 milk', update_id=6101)
    assert r1.json()['text'].startswith('Removed Amul Taaza Milk (1 L) × 1.\n\nYour Swiggy cart:')
    assert 'Amul Taaza Milk (1 L) × 2 — ₹140' in r1.json()['text']
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [
            {'spinId': 'spin-bread', 'skuId': 'sku-bread', 'quantity': 1},
            {'spinId': 'spin-milk', 'skuId': 'sku-milk', 'quantity': 2},
        ],
    }]

    # Removing >= current quantity drops the whole line.
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': 5, 'prompt': None},
        cart_sequence=[_cart([bread, milk2]), _cart([bread], to_pay='₹45')],
    )
    r2 = _post_text(client, 'remove 5 milk', update_id=6102)
    assert r2.json()['text'].startswith('Removed Amul Taaza Milk (1 L) × 2.')
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [{'spinId': 'spin-bread', 'skuId': 'sku-bread', 'quantity': 1}],
    }]


def test_remove_last_item_sends_empty_items_and_rereads_empty_cart(local_test_dsn, monkeypatch):
    milk = _item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([milk]), _cart([])],
    )
    resp = _post_text(_client(local_test_dsn), 'remove milk', update_id=6201)
    assert resp.json()['text'] == 'Removed Amul Taaza Milk (1 L) × 1.\n\nYour Swiggy cart is empty.'
    assert [args for name, args in calls if name == 'update_cart'] == [{'items': []}]


def test_remove_missing_item_or_empty_cart_writes_nothing(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'butter', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([])],
    )
    client = _client(local_test_dsn)
    r1 = _post_text(client, 'remove butter', update_id=6301)
    assert 'cart is empty' in r1.json()['text'].lower()
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'butter', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)])],
    )
    r2 = _post_text(client, 'remove butter', update_id=6302)
    assert 'Could not find "butter"' in r2.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_remove_ambiguous_items_shows_cr_buttons_and_rechecks_cart(local_test_dsn, monkeypatch):
    m1 = _item('spin-m1', 'sku-m1', 'Amul Taaza Milk', '500 ml', 1, 28)
    m2 = _item('spin-m2', 'sku-m2', 'Amul Gold Milk', '1 L', 2, 144)
    m3 = _item('spin-m3', 'sku-m3', 'Nandini Milk', '500 ml', 1, 25)
    m4 = _item('spin-m4', 'sku-m4', 'Mother Dairy Milk', '1 L', 1, 60)
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([m1, m2, m3, m4]), _cart([m1, m2, m3, m4]), _cart([m1, m3, m4], to_pay='₹113')],
    )
    client = _client(local_test_dsn)
    first = _post_text(client, 'remove milk', update_id=6401)
    buttons = first.json()['reply_markup']['inline_keyboard']
    assert len(buttons) == 3
    assert all(row[0]['callback_data'].startswith('cr_') for row in buttons)
    assert [name for name, _ in calls if name == 'update_cart'] == []

    wrong = _post_callback(client, buttons[1][0]['callback_data'], update_id=6402, user_id=999)
    assert wrong.status_code == 200
    assert [name for name, _ in calls if name == 'update_cart'] == []

    tap = _post_callback(client, buttons[1][0]['callback_data'], update_id=6403, user_id=42)
    assert tap.json()['method'] == 'sendMessage'
    assert tap.json()['text'].startswith('Removed Amul Gold Milk (1 L) × 2.')
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [
            {'spinId': 'spin-m1', 'skuId': 'sku-m1', 'quantity': 1},
            {'spinId': 'spin-m3', 'skuId': 'sku-m3', 'quantity': 1},
            {'spinId': 'spin-m4', 'skuId': 'sku-m4', 'quantity': 1},
        ],
    }]

    replay = _post_callback(client, buttons[1][0]['callback_data'], update_id=6404, user_id=42)
    assert 'expired' in replay.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_remove_uncertain_write_and_incomplete_other_item(local_test_dsn, monkeypatch):
    milk = _item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([milk, {'itemName': 'Bad Item', 'quantity': 1}])],
    )
    client = _client(local_test_dsn)
    r1 = _post_text(client, 'remove milk', update_id=6501)
    assert 'Nothing was changed' in r1.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None},
        cart_sequence=[_cart([milk]), TimeoutError('post-write timeout')],
    )
    r2 = _post_text(client, 'remove milk', update_id=6502)
    assert 'could not re-read your cart' in r2.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1
