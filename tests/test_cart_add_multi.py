import io
import json

import app.instamart_client as client_module
from app.conversation import GROQ_URL
from tests.cart_fakes import (
    json_response,
    make_cart_client,
    make_cart_item,
    post_callback,
    post_text,
    swiggy_result,
)


def _make_product(spin_id, sku_id, name, pack, price, *, max_qty=None, in_stock=True):
    variant = {
        'spinId': spin_id,
        'skuId': sku_id,
        'quantityDescription': pack,
        'price': {'offerPrice': price},
        'isInStockAndAvailable': in_stock,
    }
    if max_qty is not None:
        variant['maxQuantity'] = max_qty
    return {
        'displayName': name,
        'inStock': in_stock,
        'isAvail': in_stock,
        'variations': [variant],
    }


def _install_multi_boundary(
    monkeypatch,
    *,
    groq_obj,
    products_by_query,
    cart_sequence,
    on_update=None,
    addresses=None,
):
    calls = []
    carts = list(cart_sequence)
    cart_index = [0]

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
                return swiggy_result(
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart', 'clear_cart')]},
                    payload['id'],
                )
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
                q = args['query'].lower()
                return swiggy_result({'structuredContent': {
                    'products': products_by_query.get(q, []),
                    'similarProducts': [],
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
        raise AssertionError(f'Unexpected request: {request.full_url}')

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    return calls


def _make_client(local_test_dsn):
    return make_cart_client(local_test_dsn)


def test_multi_add_batches_clear_items_in_one_update_and_preserves_cart(local_test_dsn, monkeypatch):
    existing = make_cart_item('spin-curd', 'sku-curd', 'Curd', '400 g', 1, 35)
    after_cart = {
        'items': [
            existing,
            make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 2, 136),
            make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 50),
        ],
        'billBreakdown': {
            'lineItems': [{'label': 'Item Total', 'value': '₹221', 'note': ''}],
            'toPay': {'label': 'To Pay', 'value': '₹221'},
        },
    }
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'Amul Taaza 1L', 'quantity': 2},
                {'query': 'brown bread', 'quantity': None},
            ],
        },
        products_by_query={
            'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'brown bread': [_make_product('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 50)],
        },
        cart_sequence=[{'items': [existing]}, after_cart],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add 2 Amul Taaza 1L and brown bread').json()

    assert 'reply_markup' not in body
    assert 'Added Amul Taaza (1 L) × 2.' in body['text']
    assert 'Added Brown Bread (400 g) × 1.' in body['text']
    assert 'To Pay: ₹221' in body['text']
    update_calls = [args for name, args in calls if name == 'update_cart']
    assert len(update_calls) == 1
    assert update_calls[0] == {
        'selectedAddressId': 'addr-1',
        'items': [
            {'spinId': 'spin-curd', 'quantity': 1, 'skuId': 'sku-curd'},
            {'spinId': 'spin-milk', 'quantity': 2, 'skuId': 'sku-milk'},
            {'spinId': 'spin-bread', 'quantity': 1, 'skuId': 'sku-bread'},
        ],
    }


def test_multi_add_partial_result_adds_clear_item_shows_buttons_and_notes_missing(local_test_dsn, monkeypatch):
    after_cart = {
        'items': [make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 1, 68)],
        'billBreakdown': {'lineItems': [], 'toPay': {'label': 'To Pay', 'value': '₹68'}},
    }
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'Amul Taaza 1L', 'quantity': 1},
                {'query': 'bread', 'quantity': 1},
                {'query': 'unicorn milk', 'quantity': 1},
            ],
        },
        products_by_query={
            'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
            'unicorn milk': [],
        },
        cart_sequence=[{'items': []}, after_cart],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add Amul Taaza 1L, bread, and unicorn milk').json()

    assert 'Added Amul Taaza (1 L) × 1.' in body['text']
    assert 'No available match for "unicorn milk".' in body['text']
    assert 'Please pick which "bread" to add below.' in body['text']
    assert 'To Pay: ₹68' in body['text']
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 2
    assert [row[0]['text'] for row in rows] == ['1. Modern Bread · ₹45', '2. Harvest Bread · ₹55']
    assert '1. Modern Bread (400 g) — ₹45' in body['text']
    for row in rows:
        btn = row[0]
        assert btn['callback_data'].startswith('ca_')
        assert len(btn['callback_data'].encode('utf-8')) <= 64

    update_calls = [args for name, args in calls if name == 'update_cart']
    assert len(update_calls) == 1
    assert update_calls[0]['items'] == [{'spinId': 'spin-milk', 'quantity': 1, 'skuId': 'sku-milk'}]


def test_multi_add_two_ambiguous_items_keep_independent_button_groups(local_test_dsn, monkeypatch):
    milk_item = make_cart_item('spin-m1', 'sku-m1', 'Amul Gold', '500 ml', 1, 35)
    bread_item = make_cart_item('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 1, 55)
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'milk', 'quantity': 1},
                {'query': 'bread', 'quantity': 1},
            ],
        },
        products_by_query={
            'milk': [
                _make_product('spin-m1', 'sku-m1', 'Amul Gold', '500 ml', 35),
                _make_product('spin-m2', 'sku-m2', 'Amul Taaza', '500 ml', 28),
            ],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
        },
        cart_sequence=[
            {'items': []},
            {'items': []},
            {'items': [milk_item]},
            {'items': [milk_item]},
            {'items': [milk_item, bread_item]},
        ],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add milk and bread').json()

    assert [name for name, _ in calls if name == 'update_cart'] == []
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 4
    milk_btn1 = rows[0][0]['callback_data']
    milk_btn2 = rows[1][0]['callback_data']
    bread_btn2 = rows[3][0]['callback_data']

    tap_milk = post_callback(client, milk_btn1, update_id=4001, callback_id='cb-m').json()
    assert 'Added Amul Gold (500 ml) × 1.' in tap_milk['text']

    # Tapping the other milk button in the same group is rejected (already consumed).
    replay_milk = post_callback(client, milk_btn2, update_id=4002, callback_id='cb-m2').json()
    assert 'expired' in replay_milk['text'].lower()

    # Tapping bread's button still works independently and preserves milk!
    tap_bread = post_callback(client, bread_btn2, update_id=4003, callback_id='cb-b').json()
    assert 'Added Harvest Bread (400 g) × 1.' in tap_bread['text']
    assert 'Amul Gold' in tap_bread['text']

    update_calls = [args for name, args in calls if name == 'update_cart']
    assert len(update_calls) == 2
    assert update_calls[0]['items'] == [{'spinId': 'spin-m1', 'quantity': 1, 'skuId': 'sku-m1'}]
    assert update_calls[1]['items'] == [
        {'spinId': 'spin-m1', 'quantity': 1, 'skuId': 'sku-m1'},
        {'spinId': 'spin-b2', 'quantity': 1, 'skuId': 'sku-b2'},
    ]


def test_multi_add_sums_duplicate_spin_and_enforces_max_quantity(local_test_dsn, monkeypatch):
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'milk', 'quantity': 2},
                {'query': 'amul milk', 'quantity': 2},
            ],
        },
        products_by_query={
            'milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68, max_qty=3)],
            'amul milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68, max_qty=3)],
        },
        cart_sequence=[{'items': []}],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add 2 milk and 2 amul milk').json()

    assert 'allows at most 3' in body['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_multi_add_refuses_batch_when_existing_cart_item_missing_identifier(local_test_dsn, monkeypatch):
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'milk', 'quantity': 1},
                {'query': 'bread', 'quantity': 1},
            ],
        },
        products_by_query={
            'milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [_make_product('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 50)],
        },
        cart_sequence=[{'items': [{'itemName': 'Bad Item', 'quantity': 1}]}],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add milk and bread').json()

    assert 'Could not read your cart safely' in body['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []
    assert [name for name, _ in calls if name == 'search_products'] == []


def test_multi_add_uncertain_write_omits_followup_buttons_and_never_retries(local_test_dsn, monkeypatch):
    def fail_write(_args, _request_id):
        raise TimeoutError('network dropped')

    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'Amul Taaza 1L', 'quantity': 1},
                {'query': 'bread', 'quantity': 1},
            ],
        },
        products_by_query={
            'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
        },
        cart_sequence=[{'items': []}],
        on_update=fail_write,
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add Amul Taaza 1L and bread').json()

    assert 'could not confirm' in body['text'].lower()
    assert 'reply_markup' not in body
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_multi_add_failed_post_write_reread_reports_uncertain_without_buttons(local_test_dsn, monkeypatch):
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add',
            'query': None,
            'quantity': None,
            'prompt': None,
            'items': [
                {'query': 'Amul Taaza 1L', 'quantity': 1},
                {'query': 'bread', 'quantity': 1},
            ],
        },
        products_by_query={
            'amul taaza 1l': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
        },
        cart_sequence=[{'items': []}, TimeoutError('read failed')],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add Amul Taaza 1L and bread').json()

    assert 'could not re-read your cart' in body['text'].lower()
    assert 'reply_markup' not in body
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_multi_add_runs_searches_concurrently_and_propagates_rate_limit(local_test_dsn, monkeypatch):
    import email.message
    import threading
    from urllib.error import HTTPError

    from app.http_pool import HTTPS_POOL, HttpResponse

    barrier = threading.Barrier(2, timeout=2.0)
    groq_obj = {
        'intent': 'cart_add',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': [{'query': 'milk', 'quantity': 1}, {'query': 'bread', 'quantity': 1}],
    }
    mode = ['parallel']
    cart_items = [[]]

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        if url == GROQ_URL:
            return HttpResponse(
                status=200,
                headers=email.message.Message(),
                body=json.dumps({'choices': [{'message': {'content': json.dumps(groq_obj)}}]}).encode('utf-8'),
            )
        payload = json.loads(body)
        rpc_method = payload['method']
        if rpc_method == 'notifications/initialized':
            return HttpResponse(status=202, headers=email.message.Message(), body=b'')
        if rpc_method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif rpc_method == 'tools/list':
            result = {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart')]}
        else:
            name = payload['params']['name']
            args = payload['params']['arguments']
            if name == 'get_addresses':
                result = {'structuredContent': {
                    'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}
            elif name == 'get_cart':
                result = {'structuredContent': {'items': cart_items[0]}}
            elif name == 'search_products':
                if mode[0] == 'rate_limit' and args['query'] == 'bread':
                    hdrs = email.message.Message()
                    hdrs['Retry-After'] = '9'
                    raise HTTPError(url, 429, 'Too Many Requests', hdrs, None)
                if mode[0] == 'parallel':
                    barrier.wait()
                q = args['query']
                prod = _make_product(f'spin-{q}', f'sku-{q}', q.title(), '1 pc', 40)
                result = {'structuredContent': {'products': [prod], 'similarProducts': []}}
            elif name == 'update_cart':
                cart_items[0] = [
                    make_cart_item(it['spinId'], it.get('skuId', ''), it['spinId'].replace('spin-', '').title(), '1 pc', it['quantity'], 40 * it['quantity'])
                    for it in args['items']
                ]
                result = {'structuredContent': {'success': True, 'data': {}}}
            else:
                raise AssertionError(name)
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode('utf-8'),
        )

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    client, _ = _make_client(local_test_dsn)
    ok_body = post_text(client, 'add milk and bread', update_id=4101).json()
    assert 'Milk' in ok_body['text'] and 'Bread' in ok_body['text']

    mode[0] = 'rate_limit'
    rl_body = post_text(client, 'add milk and bread', update_id=4102).json()
    assert rl_body['text'] == 'Swiggy is busy right now. Please wait about 9 seconds and try again.'


def test_multi_add_total_qty_four_requires_confirm_and_applies_on_tap(local_test_dsn, monkeypatch):
    after_cart = {
        'items': [
            make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 2, 136),
            make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 2, 100),
        ],
    }
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None,
            'items': [{'query': 'milk', 'quantity': 2}, {'query': 'bread', 'quantity': 2}],
        },
        products_by_query={
            'milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'bread': [_make_product('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 50)],
        },
        cart_sequence=[{'items': []}, {'items': []}, after_cart],
    )
    client, _ = _make_client(local_test_dsn)
    first = post_text(client, 'add 2 milk and 2 bread', update_id=4201).json()
    assert 'Add 4 items' in first['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    confirm_key = first['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap = post_callback(client, confirm_key, update_id=4202, callback_id='cb-mc').json()
    assert 'Added Amul Taaza (1 L) × 2.' in tap['text']
    assert 'Added Brown Bread (400 g) × 2.' in tap['text']
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_multi_add_merged_duplicate_exceeding_50_rejected(local_test_dsn, monkeypatch):
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None,
            'items': [{'query': 'milk', 'quantity': 30}, {'query': 'amul milk', 'quantity': 25}],
        },
        products_by_query={
            'milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
            'amul milk': [_make_product('spin-milk', 'sku-milk', 'Amul Taaza', '1 L', 68)],
        },
        cart_sequence=[{'items': []}],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add 30 milk and 25 amul milk', update_id=4301).json()
    assert '50 limit' in body['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_multi_add_silent_drop_and_ambiguous_group_labels_and_cleanup(local_test_dsn, monkeypatch):
    calls = _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None,
            'items': [{'query': 'eggs', 'quantity': 1}, {'query': 'bread', 'quantity': 1}],
        },
        products_by_query={
            'eggs': [_make_product('spin-eggs', 'sku-eggs', 'Eggs', '6 pcs', 60)],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
        },
        cart_sequence=[{'items': []}, {'items': []}],
    )
    client, _ = _make_client(local_test_dsn)
    body = post_text(client, 'add eggs and bread', update_id=4401).json()
    assert 'unconfirmed change' in body['text'].lower()
    assert 'Added Eggs' not in body['text']
    assert 'reply_markup' not in body
    assert len([name for name, _ in calls if name == 'update_cart']) == 1

    # Verify ambiguous group labels include query name and mid-loop failure cleans up earlier groups.
    from cryptography.fernet import Fernet

    from app.connections import ConfirmedConnections, PendingConnection
    from app.shopping import Shopping

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 42)
    store.save(42, PendingConnection('tok', None, expires_at=2000000000))
    _install_multi_boundary(
        monkeypatch,
        groq_obj={
            'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None,
            'items': [{'query': 'milk', 'quantity': 1}, {'query': 'bread', 'quantity': 1}],
        },
        products_by_query={
            'milk': [
                _make_product('spin-m1', 'sku-m1', 'Amul Gold', '500 ml', 35),
                _make_product('spin-m2', 'sku-m2', 'Amul Taaza', '500 ml', 28),
            ],
            'bread': [
                _make_product('spin-b1', 'sku-b1', 'Modern Bread', '400 g', 45),
                _make_product('spin-b2', 'sku-b2', 'Harvest Bread', '400 g', 55),
            ],
        },
        cart_sequence=[{'items': []}],
    )
    shopping = Shopping(store)
    text, _kb = shopping.add_many([('milk', 1), ('bread', 1)])
    assert 'Options for "milk":' in text
    assert 'Options for "bread":' in text

    shopping.reset_in_memory_state()
    orig_store = shopping._store_cart_choices
    store_calls = [0]

    def fail_second(entries):
        store_calls[0] += 1
        if store_calls[0] == 2:
            raise RuntimeError('store failed')
        return orig_store(entries)

    monkeypatch.setattr(shopping, '_store_cart_choices', fail_second)
    text2, kb2 = shopping.add_many([('milk', 1), ('bread', 1)])
    assert 'Could not prepare selection buttons' in text2
    assert kb2 is None
    assert shopping._cart_choices == {}
