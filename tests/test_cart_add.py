import email.message
import io
import json
from urllib.error import HTTPError

import pytest

import app.instamart_client as client_module
from app.instamart_client import InstamartClient, SwiggyRateLimitError
from tests.cart_fakes import (
    install_cart_boundary,
    make_cart_client,
    post_callback,
    post_text,
    swiggy_result,
)


def _product(spin_id, sku_id, name, pack, price, *, in_stock=True, max_qty=6):
    return {
        'displayName': name,
        'inStock': in_stock,
        'isAvail': in_stock,
        'variations': [{
            'spinId': spin_id,
            'skuId': sku_id,
            'quantityDescription': pack,
            'isInStockAndAvailable': in_stock,
            'maxQuantity': max_qty,
            'price': {'offerPrice': price},
        }],
    }


def _cart_payload(items, *, to_pay='₹142'):
    return {
        'items': items,
        'billBreakdown': {
            'lineItems': [
                {'label': 'Item Total', 'value': '₹120', 'note': ''},
                {'label': 'Handling Fee', 'value': '₹12', 'note': ''},
                {'label': 'Delivery Partner Fee', 'value': 'FREE', 'note': ''},
                {'label': 'Platform Fee', 'value': '₹10', 'note': ''},
            ],
            'toPay': {'label': 'To Pay', 'value': to_pay},
        },
    }


def test_cart_write_allowlist_stays_isolated_from_read_only(monkeypatch):
    def fake_open(_self, request, timeout):
        payload = json.loads(request.data.decode('utf-8'))
        method = payload['method']
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            return swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
        if method == 'tools/list':
            return swiggy_result({'tools': [
                {'name': 'update_cart'},
                {'name': 'clear_cart'},
                {'name': 'add_gift_pack_to_cart'},
            ]}, payload['id'])
        raise AssertionError('Should not call tools/call')

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    client = InstamartClient('tok-sep')

    for forbidden in ('add_gift_pack_to_cart', 'checkout', 'search_products', 'get_cart'):
        with pytest.raises(ValueError):
            client.call_cart_write(forbidden, {})


def test_cart_write_does_not_retry_on_rate_limit(monkeypatch):
    attempts = []

    def fake_open(_self, request, timeout):
        payload = json.loads(request.data.decode('utf-8'))
        method = payload['method']
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            return swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
        if method == 'tools/list':
            return swiggy_result({'tools': [{'name': 'update_cart'}]}, payload['id'])
        attempts.append(payload['params']['name'])
        headers = email.message.Message()
        headers['Retry-After'] = '5'
        raise HTTPError(request.full_url, 429, 'Too Many Requests', headers, None)

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    with pytest.raises(SwiggyRateLimitError):
        InstamartClient('tok-429w').call_cart_write('update_cart', {'items': []})
    assert attempts == ['update_cart']


def test_unambiguous_add_preserves_existing_items_and_increments_quantity(local_test_dsn, monkeypatch):
    existing_bread = {
        'spinId': 'spin-bread',
        'skuId': 'sku-bread',
        'itemName': 'Brown Bread',
        'itemVariant': '400 g',
        'quantity': 1,
        'discountedFinalPrice': 45,
        'isInStockAndAvailable': True,
    }
    existing_milk = {
        'spinId': 'spin-milk',
        'skuId': 'sku-milk',
        'itemName': 'Amul Taaza',
        'itemVariant': '1 L',
        'quantity': 1,
        'discountedFinalPrice': 70,
        'isInStockAndAvailable': True,
    }
    updated_milk = dict(existing_milk, quantity=2, discountedFinalPrice=140)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'Amul Taaza 1L', 'quantity': None, 'prompt': None, 'items': None},
        products=[_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 70, max_qty=6)],
        cart_sequence=[
            _cart_payload([existing_bread, existing_milk]),
            _cart_payload([existing_bread, updated_milk], to_pay='₹207'),
        ],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'add Amul Taaza 1L')
    assert resp.status_code == 200
    text = resp.json()['text']
    assert text.startswith('Added Amul Taaza (1 L) × 1 (now 2 in cart).\n\n🛒 <b>Your Swiggy cart:</b>')
    assert 'Brown Bread (400 g) × 1 — ₹45' in text
    assert 'Amul Taaza (1 L) × 2 — ₹140' in text
    assert 'To Pay: ₹207' in text

    update_calls = [args for name, args in calls if name == 'update_cart']
    assert update_calls == [{
        'selectedAddressId': 'addr-1',
        'items': [
            {'spinId': 'spin-bread', 'skuId': 'sku-bread', 'quantity': 1},
            {'spinId': 'spin-milk', 'skuId': 'sku-milk', 'quantity': 2},
        ],
    }]


def test_ambiguous_add_shows_up_to_three_buttons_and_tap_sends_full_reply(local_test_dsn, monkeypatch):
    long_items = [{
        'spinId': f'spin-existing-{i}',
        'skuId': f'sku-existing-{i}',
        'itemName': f'Existing Grocery Item Number {i}',
        'itemVariant': '500 g',
        'quantity': 1,
        'discountedFinalPrice': 50,
        'isInStockAndAvailable': True,
    } for i in range(4)]
    added_milk = {
        'spinId': 'spin-2',
        'skuId': 'sku-2',
        'itemName': 'Amul Gold',
        'itemVariant': '1 L',
        'quantity': 2,
        'discountedFinalPrice': 144,
        'isInStockAndAvailable': True,
    }
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 2, 'prompt': None, 'items': None},
        products=[
            _product('spin-1', 'sku-1', 'Amul Taaza', '500 ml', 28),
            _product('spin-2', 'sku-2', 'Amul Gold', '1 L', 72),
            _product('spin-3', 'sku-3', 'Nandini GoodLife', '1 L', 60),
            _product('spin-4', 'sku-4', 'Mother Dairy', '500 ml', 29),
        ],
        cart_sequence=[
            _cart_payload(long_items),
            _cart_payload(long_items + [added_milk], to_pay='₹366'),
        ],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'add 2 milk')
    assert resp.status_code == 200
    body = resp.json()
    buttons = body['reply_markup']['inline_keyboard']
    assert len(buttons) == 3
    assert all(row[0]['callback_data'].startswith('ca_') for row in buttons)
    assert buttons[1][0]['text'] == '2. Amul Gold · ₹72'
    assert [name for name, _ in calls if name == 'update_cart'] == []

    wrong = post_callback(client, buttons[1][0]['callback_data'], update_id=3003, user_id=999)
    assert wrong.status_code == 200
    assert [name for name, _ in calls if name == 'update_cart'] == []

    tap = post_callback(client, buttons[1][0]['callback_data'], update_id=3004, user_id=42)
    assert tap.status_code == 200
    tap_body = tap.json()
    assert tap_body['method'] == 'sendMessage'
    assert len(tap_body['text']) > 200
    assert tap_body['text'].startswith('Added Amul Gold (1 L) × 2.')
    assert 'To Pay: ₹366' in tap_body['text']

    replay = post_callback(client, buttons[1][0]['callback_data'], update_id=3005, user_id=42)
    assert 'expired' in replay.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_ambiguous_address_on_add_prompts_before_search(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'curd', 'quantity': 1, 'prompt': None, 'items': None},
        addresses={
            'addresses': [
                {'id': 'addr-home', 'addressLine': 'Home'},
                {'id': 'addr-office', 'addressLine': 'Office'},
            ],
            'pagination': {'total': 2, 'hasMore': False},
            'resolution': {'defaultAddressId': None},
        },
        products=[_product('spin-curd', 'sku-curd', 'Amul Dahi', '400 g', 35)],
        cart_sequence=[
            _cart_payload([]),
            _cart_payload([{
                'spinId': 'spin-curd', 'skuId': 'sku-curd',
                'itemName': 'Amul Dahi', 'itemVariant': '400 g',
                'quantity': 1, 'discountedFinalPrice': 35,
            }], to_pay='₹57'),
        ],
    )
    client, _ = make_cart_client(local_test_dsn)
    first = post_text(client, 'add curd')
    buttons = first.json()['reply_markup']['inline_keyboard']
    assert len(buttons) == 2
    assert all(row[0]['callback_data'].startswith('ca_') for row in buttons)
    assert [name for name, _ in calls if name == 'update_cart'] == []

    second = post_callback(client, buttons[1][0]['callback_data'])
    assert second.json()['text'].startswith('Added Amul Dahi (400 g) × 1.')
    update_args = [args for name, args in calls if name == 'update_cart']
    assert update_args[0]['selectedAddressId'] == 'addr-office'


def test_refuses_write_on_no_match_similar_only_max_qty_or_incomplete_existing_cart(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'rare milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[],
        similar_products=[_product('spin-sim', 'sku-sim', 'Other Milk', '1 L', 60)],
    )
    client, _ = make_cart_client(local_test_dsn)
    r1 = post_text(client, 'add rare milk', update_id=4001)
    assert 'No available matching product found' in r1.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 3, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70, max_qty=4)],
        cart_sequence=[_cart_payload([{
            'spinId': 'spin-m', 'skuId': 'sku-m',
            'itemName': 'Amul Milk', 'itemVariant': '1 L',
            'quantity': 2, 'discountedFinalPrice': 140,
        }])],
    )
    r2 = post_text(client, 'add 3 milk', update_id=4002)
    assert 'allows at most 4' in r2.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70)],
        cart_sequence=[_cart_payload([{'itemName': 'Mystery Item', 'quantity': 1}])],
    )
    r3 = post_text(client, 'add milk', update_id=4003)
    assert 'Nothing was changed' in r3.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_uncertain_write_on_error_or_failed_reread_never_retries(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70)],
        cart_sequence=[_cart_payload([])],
        on_update=lambda _args, rid: swiggy_result({'isError': True}, rid),
    )
    client, _ = make_cart_client(local_test_dsn)
    r1 = post_text(client, 'add milk', update_id=5001)
    assert 'could not confirm' in r1.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70)],
        cart_sequence=[_cart_payload([]), TimeoutError('slow cart read')],
    )
    r2 = post_text(client, 'add milk', update_id=5002)
    assert 'could not re-read your cart' in r2.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70)],
        cart_sequence=[_cart_payload([])],
        on_update=lambda _args, rid: swiggy_result({'structuredContent': {'success': False}}, rid),
    )
    r3 = post_text(client, 'add milk', update_id=5003)
    assert 'could not confirm' in r3.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_stacked_qty_equal_to_four_requires_confirm_button(local_test_dsn, monkeypatch):
    milk3 = {
        'spinId': 'spin-m', 'skuId': 'sku-m',
        'itemName': 'Amul Milk', 'itemVariant': '1 L',
        'quantity': 3, 'discountedFinalPrice': 210, 'isInStockAndAvailable': True,
    }
    milk4 = dict(milk3, quantity=4, discountedFinalPrice=280)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70, max_qty=10)],
        cart_sequence=[_cart_payload([milk3]), _cart_payload([milk3]), _cart_payload([milk4], to_pay='₹280')],
    )
    client, _ = make_cart_client(local_test_dsn)
    first = post_text(client, 'add 1 milk', update_id=5101).json()
    assert 'total 4 in cart' in first['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    confirm_key = first['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap = post_callback(client, confirm_key, update_id=5102, callback_id='cb-c4').json()
    assert tap['text'].startswith('Added Amul Milk (1 L) × 1 (now 4 in cart).')
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_add_rejects_total_exceeding_max_quantity_50(local_test_dsn, monkeypatch):
    milk40 = {
        'spinId': 'spin-m', 'skuId': 'sku-m',
        'itemName': 'Amul Milk', 'itemVariant': '1 L',
        'quantity': 40, 'discountedFinalPrice': 2800, 'isInStockAndAvailable': True,
    }
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 15, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70, max_qty=100)],
        cart_sequence=[_cart_payload([milk40])],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'add 15 milk', update_id=5201).json()
    assert '50 limit' in resp['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_add_silent_drop_reports_unconfirmed_change(local_test_dsn, monkeypatch):
    milk1 = {
        'spinId': 'spin-m', 'skuId': 'sku-m',
        'itemName': 'Amul Milk', 'itemVariant': '1 L',
        'quantity': 1, 'discountedFinalPrice': 70, 'isInStockAndAvailable': True,
    }
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        products=[_product('spin-m', 'sku-m', 'Amul Milk', '1 L', 70, max_qty=6)],
        cart_sequence=[_cart_payload([milk1]), _cart_payload([milk1])],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'add milk', update_id=5301).json()
    assert 'unconfirmed change' in resp['text'].lower()
    assert not resp['text'].startswith('Added ')
    assert 'reply_markup' not in resp
    assert len([name for name, _ in calls if name == 'update_cart']) == 1
