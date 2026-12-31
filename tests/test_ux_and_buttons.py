"""Public webhook behavioral tests for UX hints, large-quantity confirm, search options, and cart controls."""

import io
import json

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import (
    json_response,
    make_cart_item,
    post_callback,
    post_text,
    swiggy_result,
)
from tests.http_fakes import patch_https_pool


def _make_webhook(local_test_dsn, monkeypatch, *, groq_payloads, products=None, cart_items=None):
    calls = []
    idx = [0]

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            obj = groq_payloads[min(idx[0], len(groq_payloads) - 1)]
            idx[0] += 1
            return json_response({'choices': [{'message': {'content': json.dumps(obj)}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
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
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart', 'clear_cart')]},
                    payload['id'],
                )
            name = payload['params']['name']
            calls.append(name)
            if name == 'get_addresses':
                return swiggy_result({'structuredContent': {
                    'addresses': [{'id': 'addr-1', 'addressLine': '12 Green Lane', 'isDefault': True}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'search_products':
                return swiggy_result({'structuredContent': {'products': products or [], 'similarProducts': []}}, payload['id'])
            if name == 'get_cart':
                return swiggy_result({'structuredContent': {'items': cart_items or []}}, payload['id'])
            if name == 'update_cart':
                return swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', 'ref', expires_at=2000000000))
    client = TestClient(create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic')))
    return client, calls


@pytest.mark.parametrize('prefix,expected_word', [
    ('sa_old', 'address'),
    ('to_old', 'track'),
    ('ro_old', 'reorder'),
    ('co_old', 'checkout'),
    ('ca_old', 'cart'),
    ('cr_old', 'cart'),
    ('cc_old', 'cart'),
    ('ct_old', 'cart'),
    ('sr_old', 'search'),
    ('cx_old', 'already closed'),
])
def test_expired_button_returns_retry_hint_over_webhook(local_test_dsn, monkeypatch, prefix, expected_word):
    client, _calls = _make_webhook(local_test_dsn, monkeypatch, groq_payloads=[])
    body = post_callback(client, prefix, update_id=8101, callback_id='cb-exp').json()
    assert expected_word in body['text'].lower()


def test_large_quantity_requires_confirm_and_cancel_prevents_write(local_test_dsn, monkeypatch):
    products = [{
        'displayName': 'Amul Taaza',
        'inStock': True,
        'isAvail': True,
        'variations': [{
            'spinId': 'sp1',
            'skuId': 'sk1',
            'quantityDescription': '1 L',
            'price': {'offerPrice': 74},
            'isInStockAndAvailable': True,
            'maxQuantity': 10,
        }],
    }]
    client, calls = _make_webhook(
        local_test_dsn,
        monkeypatch,
        groq_payloads=[{'intent': 'cart_add', 'query': 'milk', 'quantity': 4, 'prompt': None, 'items': None}],
        products=products,
    )
    reply = post_text(client, 'add 4 milk', update_id=8201).json()
    assert reply['text'] == 'Add 4 × Amul Taaza (1 L)?'
    assert 'update_cart' not in calls
    row = reply['reply_markup']['inline_keyboard'][0]
    assert [btn['text'] for btn in row] == ['Add 4', 'Cancel']

    cancelled = post_callback(client, row[1]['callback_data'], update_id=8202, callback_id='cb-cx').json()
    assert cancelled['text'] == 'Cancelled. Nothing was added.'
    assert 'update_cart' not in calls


def test_product_search_more_options_reuses_candidates_and_keeps_prices(local_test_dsn, monkeypatch):
    products = [
        {
            'displayName': f'Milk {i}',
            'inStock': True,
            'isAvail': True,
            'variations': [{
                'spinId': f'sp{i}',
                'skuId': f'sk{i}',
                'quantityDescription': '1 L',
                'price': {'offerPrice': 50 + i},
                'isInStockAndAvailable': True,
            }],
        }
        for i in range(1, 5)
    ]
    client, calls = _make_webhook(
        local_test_dsn,
        monkeypatch,
        groq_payloads=[{'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None}],
        products=products,
    )
    reply = post_text(client, 'milk', update_id=8301).json()
    assert reply['text'] == 'Milk 1 — 1 L — ₹51'
    row = reply['reply_markup']['inline_keyboard'][0]
    assert [btn['text'] for btn in row] == ['Add 1', 'More options', '🛒 Cart']
    assert calls.count('search_products') == 1

    more = post_callback(client, row[1]['callback_data'], update_id=8302, callback_id='cb-more').json()
    assert calls.count('search_products') == 1
    assert '1. Milk 2 (1 L) — ₹52' in more['text']
    assert '3. Milk 4 (1 L) — ₹54' in more['text']
    assert all(r[0]['text'].startswith('Add ') and '₹' in r[0]['text'] for r in more['reply_markup']['inline_keyboard'])


def test_cart_controls_for_three_vs_four_items_over_webhook(local_test_dsn, monkeypatch):
    three_items = [make_cart_item(f'sp{i}', f'sk{i}', f'Item {i}', '1 pc', 1, 10 * i) for i in range(1, 4)]
    client3, _ = _make_webhook(local_test_dsn, monkeypatch, groq_payloads=[], cart_items=three_items)
    kb3 = post_text(client3, '/cart', update_id=8401).json()['reply_markup']['inline_keyboard']
    assert len(kb3) == 4
    assert kb3[0][0]['text'].startswith('−1 ')
    assert kb3[0][1]['text'].startswith('+1 ')
    assert kb3[0][2]['text'] == 'Remove'
    assert [b['text'] for b in kb3[-1]] == ['Review checkout', 'Clear cart']

    four_items = [make_cart_item(f'sp{i}', f'sk{i}', f'Item {i}', '1 pc', 1, 10 * i) for i in range(1, 5)]
    client4, _ = _make_webhook(local_test_dsn, monkeypatch, groq_payloads=[], cart_items=four_items)
    body4 = post_text(client4, '/cart', update_id=8402).json()
    assert len(body4['reply_markup']['inline_keyboard']) == 1
    assert [b['text'] for b in body4['reply_markup']['inline_keyboard'][0]] == ['Review checkout', 'Clear cart']
    assert "Send 'remove &lt;item&gt;' to edit an item." in body4['text']
