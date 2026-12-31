import io
import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter, Interpretation, match_shortcut
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import json_response, post_callback, post_text, swiggy_result


def test_exact_shortcuts_match_and_mixed_phrases_do_not():
    assert match_shortcut('hi') == Interpretation('chat_help')
    assert match_shortcut('hi what can you do') == Interpretation('chat_help')
    assert match_shortcut('thanks!') == Interpretation('chat_help')
    assert match_shortcut('Thank You.') == Interpretation('chat_help')
    assert match_shortcut('  SHOW MY CART!! ') == Interpretation('cart_lookup')
    assert match_shortcut('Mera Cart?') == Interpretation('cart_lookup')
    assert match_shortcut('mera cart dikhao') == Interpretation('cart_lookup')
    assert match_shortcut('cart dikhao') == Interpretation('cart_lookup')
    assert match_shortcut('show my cart and bill') == Interpretation('cart_lookup')
    assert match_shortcut('whats in my cart?') == Interpretation('cart_lookup')
    assert match_shortcut("what's in my cart?") == Interpretation('cart_lookup')
    assert match_shortcut('mera bill') == Interpretation('cart_lookup')
    assert match_shortcut('mera bill dikhao') == Interpretation('cart_lookup')
    assert match_shortcut('show my bill') == Interpretation('cart_lookup')
    assert match_shortcut('clear cart') == Interpretation('cart_clear')
    assert match_shortcut('clear my cart') == Interpretation('cart_clear')
    assert match_shortcut('empty cart') == Interpretation('cart_clear')
    assert match_shortcut('empty my cart') == Interpretation('cart_clear')
    assert match_shortcut('cart khaali karo') == Interpretation('cart_clear')
    assert match_shortcut('cart khali karo') == Interpretation('cart_clear')
    assert match_shortcut('orders.') == Interpretation('order_history')
    assert match_shortcut('mere orders') == Interpretation('order_history')
    assert match_shortcut('mere orders dikhao') == Interpretation('order_history')
    assert match_shortcut('orders dikhao') == Interpretation('order_history')
    assert match_shortcut('order history') == Interpretation('order_history')
    assert match_shortcut('recent orders') == Interpretation('order_history')
    assert match_shortcut('change address') == Interpretation('address_list')
    assert match_shortcut('switch address') == Interpretation('address_list')
    assert match_shortcut('mere addresses') == Interpretation('address_list')
    assert match_shortcut('mere addresses dikhao') == Interpretation('address_list')
    assert match_shortcut('addresses dikhao') == Interpretation('address_list')
    assert match_shortcut('saved addresses') == Interpretation('address_list')
    assert match_shortcut('track my order') == Interpretation('order_track')
    assert match_shortcut('mera order kaha hai?') == Interpretation('order_track')
    assert match_shortcut('mera order kahan hai?') == Interpretation('order_track')
    assert match_shortcut('where is my order?') == Interpretation('order_track')
    assert match_shortcut('where is my delivery?') == Interpretation('order_track')
    assert match_shortcut('reorder') == Interpretation('reorder_preview')
    assert match_shortcut('reorder my last order') == Interpretation('reorder_preview')
    assert match_shortcut('repeat last order') == Interpretation('reorder_preview')
    assert match_shortcut('repeat my last order') == Interpretation('reorder_preview')
    assert match_shortcut('place my order') == Interpretation('checkout_request')
    assert match_shortcut('order my cart') == Interpretation('checkout_request')
    assert match_shortcut('buy my cart') == Interpretation('checkout_request')
    assert match_shortcut('review checkout') == Interpretation('checkout_request')

    assert match_shortcut('/cart') == Interpretation('cart_lookup')
    assert match_shortcut('  /ORDERS  ') == Interpretation('order_history')
    assert match_shortcut('/Addresses') == Interpretation('address_list')
    assert match_shortcut('/help') == Interpretation('chat_help')
    assert match_shortcut('/clear') == Interpretation('cart_clear')
    assert match_shortcut('/checkout') == Interpretation('checkout_request')
    assert match_shortcut('/start') == Interpretation('chat_help')

    assert match_shortcut('/foo') is None
    assert match_shortcut('/delete') is None
    assert match_shortcut('/pay') is None
    assert match_shortcut('/disconnect') is None
    assert match_shortcut('/start token') is None
    assert match_shortcut('/cart?') is None
    assert match_shortcut('yes') is None
    assert match_shortcut('ok') is None
    assert match_shortcut('confirm') is None
    assert match_shortcut('remove milk from cart') is None
    assert match_shortcut('show cart and checkout') is None
    assert match_shortcut('clear cart and checkout') is None
    assert match_shortcut('add 2 bread') is None
    assert match_shortcut('milk') is None
    assert match_shortcut('doodh') is None


def test_shortcuts_skip_groq_and_address_cache_reuses_within_ttl(local_test_dsn, monkeypatch):
    groq_calls = []
    swiggy_calls = []

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            groq_calls.append(json.loads(request.data.decode('utf-8'))['messages'][1]['content'])
            return json_response({'choices': [{'message': {'content': json.dumps({
                'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None,
            })}}]})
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
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart')]},
                    payload['id'],
                )
            name = payload['params']['name']
            swiggy_calls.append(name)
            if name == 'get_addresses':
                return swiggy_result({'structuredContent': {
                    'addresses': [
                        {'id': 'addr-1', 'addressLine': '12 Green Lane', 'addressCategory': 'HOME', 'addressTag': 'Home'},
                        {'id': 'addr-2', 'addressLine': '45 Tech Park', 'addressCategory': 'WORK', 'addressTag': 'Office'},
                    ],
                    'pagination': {'total': 2, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'search_products':
                return swiggy_result({'structuredContent': {
                    'products': [{
                        'displayName': 'Amul Taaza', 'inStock': True, 'isAvail': True,
                        'variations': [{'spinId': 's1', 'skuId': 'k1', 'quantityDescription': '1 L',
                                        'price': {'offerPrice': 68}, 'isInStockAndAvailable': True}],
                    }],
                    'similarProducts': [],
                }}, payload['id'])
            if name == 'get_cart':
                return swiggy_result({'structuredContent': {'items': []}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', 'ref', expires_at=2000000000))
    client = TestClient(create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic')))

    # Shortcuts make 0 Groq calls.
    post_text(client, 'hi', update_id=9101)
    post_text(client, 'cart', update_id=9102)
    assert groq_calls == []

    # First search fetches get_addresses; second search reuses cache.
    post_text(client, 'milk', update_id=9103)
    post_text(client, 'milk', update_id=9104)
    assert swiggy_calls.count('get_addresses') == 1
    assert swiggy_calls.count('search_products') == 2

    # Switching address refreshes list and invalidates cache so next lookup refreshes get_addresses.
    addr_reply = post_text(client, 'addresses', update_id=9105).json()
    office_key = addr_reply['reply_markup']['inline_keyboard'][1][0]['callback_data']
    post_callback(client, office_key, update_id=9106, callback_id='cb-sw')
    assert swiggy_calls.count('get_addresses') == 2
    post_text(client, 'milk', update_id=9107)
    assert swiggy_calls.count('get_addresses') == 3
