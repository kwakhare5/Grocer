import email.message
import io
import json
from urllib.error import HTTPError

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter
from app.instamart_results import SwiggyToolError, format_cart, parse_tool_result
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app


def _json_response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


def _swiggy_result(payload, request_id):
    return _json_response({'jsonrpc': '2.0', 'id': request_id, 'result': payload})


def _sample_cart(*, items=None, bill=True, cart_total='₹127'):
    payload = {
        'selectedAddress': '42 Private Lane, Mumbai',
        'selectedAddressDetails': {
            'id': 'addr-secret-1',
            'address': '42 Private Lane',
            'area': 'Private Area',
            'name': 'Secret Person',
            'mobile': '9876543210',
            'lat': 19.076,
            'lng': 72.877,
            'annotation': 'Home',
            'category': 'HOME',
            'flatNo': '101',
            'city': 'Mumbai',
        },
        'cartTotalAmount': cart_total,
        'items': items if items is not None else [{
            'spinId': 'spin-1',
            'skuId': 'sku-1',
            'productId': 'prod-1',
            'itemName': 'Amul Taaza Toned Milk',
            'itemVariant': '1 L',
            'quantity': 2,
            'storeId': 999,
            'isInStockAndAvailable': True,
            'mrp': 60,
            'discountedFinalPrice': 108,
            'imageUrl': 'https://example.test/milk.png',
            'maxQuantity': 5,
            'maxQuantityMessage': '',
        }],
        'superData': {'userStatus': 'REGULAR'},
        'cartId': 'cart-secret-999',
        'couponsEnabled': True,
    }
    if bill is True:
        payload['billBreakdown'] = {
            'lineItems': [
                {'label': 'Item Total', 'value': '₹108', 'note': ''},
                {'label': 'Handling Charge', 'value': '₹4', 'note': ''},
                {'label': 'Delivery Fee', 'value': '₹15', 'note': 'Standard'},
                {'label': 'Tip', 'value': '₹0', 'note': ''},
            ],
            'toPay': {'label': 'To Pay', 'value': '₹127'},
        }
    elif bill is not False:
        payload['billBreakdown'] = bill
    return payload


def _install_cart_boundary(monkeypatch, cart_factory, *, groq_intent='cart_lookup', swiggy_calls=None):
    calls = swiggy_calls if swiggy_calls is not None else []

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return _json_response({'choices': [{'message': {'content': json.dumps({
                'intent': groq_intent, 'query': None, 'quantity': None, 'prompt': None, 'items': None,
            })}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
            client_module._LAST_CALL = 0.0
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            name = payload['params']['name'] if method == 'tools/call' else method
            calls.append(name)
            if method == 'notifications/initialized':
                resp = io.BytesIO(b'')
                resp.status = 202
                return resp
            if method == 'initialize':
                return _swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                return _swiggy_result(
                    {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}, {'name': 'get_cart'}]},
                    payload['id'],
                )
            if name == 'get_cart':
                assert payload['params']['arguments'] == {}
                return cart_factory(payload['id'])
        raise AssertionError(f'Unexpected URL or tool: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def _client(local_test_dsn, *, token='tok', expires_at=2000000000):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    if token is not None:
        store.save(user_id, PendingConnection(token, None, expires_at=expires_at))
    app = create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app)


def _post_text(client, text, update_id=2001):
    return client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={
            'update_id': update_id,
            'message': {'from': {'id': 42}, 'chat': {'id': 42, 'type': 'private'}, 'text': text},
        },
    )


def test_populated_cart_formats_verified_items_and_bill_without_personal_data(local_test_dsn, monkeypatch):
    calls = _install_cart_boundary(
        monkeypatch,
        lambda rid: _swiggy_result({'isError': False, 'structuredContent': _sample_cart()}, rid),
    )
    resp = _post_text(_client(local_test_dsn), "what's in my cart?")
    assert resp.status_code == 200
    text = resp.json()['text']
    assert 'Amul Taaza Toned Milk (1 L) × 2 — ₹108' in text
    assert 'Item Total: ₹108' in text
    assert 'Delivery Fee: ₹15 (Standard)' in text
    assert 'To Pay: ₹127' in text
    assert 'get_addresses' not in calls
    assert calls.count('get_cart') == 1
    for secret in ('42 Private Lane', '9876543210', 'Secret Person', 'cart-secret-999', 'addr-secret-1'):
        assert secret not in text


def test_empty_cart_returns_distinct_message(local_test_dsn, monkeypatch):
    _install_cart_boundary(
        monkeypatch,
        lambda rid: _swiggy_result({'isError': False, 'structuredContent': _sample_cart(items=[], bill=False)}, rid),
    )
    resp = _post_text(_client(local_test_dsn), 'show my cart')
    assert resp.status_code == 200
    assert resp.json()['text'] == 'Your Swiggy cart is empty.'


def test_missing_and_invalid_bill_fields_are_flagged_never_guessed_zero():
    envelope = parse_tool_result({'structuredContent': _sample_cart(bill={
        'lineItems': [
            {'label': 'Item Total', 'value': '₹108', 'note': ''},
            {'label': 'Delivery Fee', 'value': None, 'note': ''},
            {'label': 'Handling Charge', 'value': -5, 'note': ''},
            {'label': 'Platform Fee', 'value': float('nan'), 'note': ''},
            {'label': 'Rain Fee', 'value': '-₹10', 'note': ''},
        ],
        'toPay': {'label': 'To Pay', 'value': ''},
    })})
    text = format_cart(envelope)
    assert 'Item Total: ₹108' in text
    assert 'Final total: not returned by Swiggy.' in text
    assert 'Unavailable bill lines: Delivery Fee, Handling Charge, Platform Fee, Rain Fee' in text
    assert '₹0' not in text
    assert '₹127' not in text


def test_absent_bill_section_is_explicitly_flagged():
    envelope = parse_tool_result({'structuredContent': _sample_cart(bill=False)})
    text = format_cart(envelope)
    assert 'Amul Taaza Toned Milk (1 L) × 2 — ₹108' in text
    assert 'Bill breakdown: not returned by Swiggy.' in text
    assert 'Final total: not returned by Swiggy.' in text
    assert '₹0' not in text


@pytest.mark.parametrize('raw_result', [
    {'isError': True, 'structuredContent': _sample_cart()},
    {'structuredContent': {'success': False, 'error': 'denied'}},
    {'structuredContent': {'items': 'not-a-list'}},
    {'structuredContent': {'items': [{'itemName': 'Milk'}]}},
    {'structuredContent': {'items': [{'itemName': 'Milk', 'quantity': True}]}},
])
def test_invalid_or_error_cart_raises_swiggy_error(raw_result):
    with pytest.raises(SwiggyToolError):
        format_cart(parse_tool_result(raw_result))


def test_cart_failure_expired_and_rate_limit_replies_are_distinct(local_test_dsn, monkeypatch):
    _install_cart_boundary(
        monkeypatch,
        lambda rid: _swiggy_result({'isError': True, 'structuredContent': _sample_cart()}, rid),
    )
    err_resp = _post_text(_client(local_test_dsn), 'show my cart', update_id=2002)
    assert err_resp.json()['text'] == 'Could not read your cart right now. Please try again.'
    assert 'empty' not in err_resp.json()['text'].lower()

    expired_resp = _post_text(_client(local_test_dsn, token='old', expires_at=1), 'show my cart', update_id=2003)
    assert expired_resp.json()['text'] == 'Please sign in to Swiggy again.'

    def rate_limit_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return _json_response({'choices': [{'message': {'content': json.dumps({
                'intent': 'cart_lookup', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
            })}}]})
        headers = email.message.Message()
        headers['Retry-After'] = '8'
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    monkeypatch.setattr('urllib.request.OpenerDirector.open', rate_limit_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    rl_resp = _post_text(_client(local_test_dsn), 'show my cart', update_id=2004)
    assert rl_resp.json()['text'] == 'Swiggy is busy right now. Please wait about 8 seconds and try again.'


def test_repeated_cart_lookup_fetches_fresh_data_with_no_stale_cache(local_test_dsn, monkeypatch):
    step = [0]

    def cart_factory(rid):
        step[0] += 1
        if step[0] == 1:
            return _swiggy_result({'isError': False, 'structuredContent': _sample_cart()}, rid)
        return _swiggy_result({'isError': False, 'structuredContent': _sample_cart(items=[], bill=False)}, rid)

    calls = _install_cart_boundary(monkeypatch, cart_factory)
    client = _client(local_test_dsn)
    first = _post_text(client, 'show my cart', update_id=2005).json()['text']
    second = _post_text(client, 'check my cart again', update_id=2006).json()['text']
    assert 'Amul Taaza Toned Milk' in first
    assert second == 'Your Swiggy cart is empty.'
    assert calls.count('get_cart') == 2


@pytest.mark.parametrize('intent', ['write_blocked', 'not_yet_supported'])
def test_blocked_and_unsupported_intents_never_call_get_cart(local_test_dsn, monkeypatch, intent):
    calls = _install_cart_boundary(
        monkeypatch,
        lambda rid: _swiggy_result({'isError': False, 'structuredContent': _sample_cart()}, rid),
        groq_intent=intent,
    )
    resp = _post_text(_client(local_test_dsn), 'do something', update_id=2007)
    assert resp.status_code == 200
    assert calls == []
