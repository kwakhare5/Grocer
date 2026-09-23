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


def _post_text(client, text, *, update_id=7001, user_id=42):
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


def _post_callback(client, data, *, update_id=7002, user_id=42):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={
            'update_id': update_id,
            'callback_query': {
                'id': 'cb-c',
                'data': data,
                'from': {'id': user_id},
                'message': {'chat': {'id': user_id, 'type': 'private'}},
            },
        },
    )


def _item(spin_id, name, variant, qty, price):
    return {
        'spinId': spin_id,
        'skuId': f'sku-{spin_id}',
        'itemName': name,
        'itemVariant': variant,
        'quantity': qty,
        'discountedFinalPrice': price,
        'isInStockAndAvailable': True,
    }


def _client(local_test_dsn):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', None, expires_at=2000000000))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app), store


def _install_boundary(monkeypatch, *, groq_obj, cart_sequence, on_clear=None):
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
            if name == 'clear_cart':
                if on_clear is not None:
                    return on_clear(args, payload['id'])
                return _swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def test_parse_cart_clear_rejects_extra_fields():
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None,
    })) == Interpretation('cart_clear')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': 'milk', 'quantity': None, 'prompt': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': 1, 'prompt': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': 'sure?',
    })) == Interpretation('provider_error')


def test_clear_empty_cart_writes_nothing_and_shows_no_button(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None},
        cart_sequence=[{'items': []}],
    )
    client, _ = _client(local_test_dsn)
    resp = _post_text(client, 'clear cart', update_id=7101)
    assert resp.json()['text'] == 'Your Swiggy cart is empty.'
    assert 'reply_markup' not in resp.json()
    assert [name for name, _ in calls if name == 'clear_cart'] == []


def test_clear_requires_fresh_button_tap_and_rejects_wrong_user_replay_and_stale_snapshot(local_test_dsn, monkeypatch):
    non_empty = {'items': [_item('spin-1', 'Amul Milk', '1 L', 1, 70), _item('spin-2', 'Bread', '400 g', 1, 45)]}
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None},
        cart_sequence=[non_empty, {'items': []}],
    )
    client, store = _client(local_test_dsn)

    req = _post_text(client, 'clear my cart', update_id=7201)
    body = req.json()
    assert 'Clear all 2 items' in body['text']
    button = body['reply_markup']['inline_keyboard'][0][0]
    assert button['callback_data'].startswith('cc_')
    assert button['text'] == 'Clear cart'
    assert [name for name, _ in calls if name == 'clear_cart'] == []

    # Wrong sender tap does nothing.
    wrong = _post_callback(client, button['callback_data'], update_id=7202, user_id=999)
    assert wrong.status_code == 200
    assert [name for name, _ in calls if name == 'clear_cart'] == []

    # Real owner tap clears and re-reads empty cart.
    tap = _post_callback(client, button['callback_data'], update_id=7203, user_id=42)
    assert tap.json()['method'] == 'sendMessage'
    assert tap.json()['text'] == 'Cart cleared.\n\nYour Swiggy cart is empty.'
    assert [name for name, _ in calls if name == 'clear_cart'] == ['clear_cart']

    # Replayed tap is rejected with zero extra write.
    replay = _post_callback(client, button['callback_data'], update_id=7204, user_id=42)
    assert 'expired' in replay.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'clear_cart']) == 1

    # Stale connection snapshot rejects button without calling clear_cart.
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None},
        cart_sequence=[non_empty],
    )
    req2 = _post_text(client, 'empty cart', update_id=7205)
    key2 = req2.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    store.save(42, PendingConnection('tok-new', None, expires_at=2000000000))
    stale = _post_callback(client, key2, update_id=7206, user_id=42)
    assert 'connection changed' in stale.json()['text'].lower()
    assert [name for name, _ in calls if name == 'clear_cart'] == []


def test_clear_uncertain_write_and_non_empty_reread_are_honest(local_test_dsn, monkeypatch):
    non_empty = {'items': [_item('spin-1', 'Amul Milk', '1 L', 1, 70)]}
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None},
        cart_sequence=[non_empty, non_empty],
    )
    client, _ = _client(local_test_dsn)
    req = _post_text(client, 'clear cart', update_id=7301)
    key = req.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap = _post_callback(client, key, update_id=7302, user_id=42)
    assert 'not empty yet' in tap.json()['text'].lower()
    assert [name for name, _ in calls if name == 'clear_cart'] == ['clear_cart']

    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None},
        cart_sequence=[non_empty, TimeoutError('slow cart read')],
    )
    req2 = _post_text(client, 'clear cart', update_id=7303)
    key2 = req2.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap2 = _post_callback(client, key2, update_id=7304, user_id=42)
    assert 'could not re-read your cart' in tap2.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'clear_cart']) == 1


def test_text_yes_never_calls_clear_cart(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_obj={'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': 'What would you like me to do?'},
        cart_sequence=[{'items': [_item('spin-1', 'Amul Milk', '1 L', 1, 70)]}],
    )
    client, _ = _client(local_test_dsn)
    resp = _post_text(client, 'yes', update_id=7401)
    assert resp.status_code == 200
    assert calls == []
