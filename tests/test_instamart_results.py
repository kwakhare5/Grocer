import pytest

from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    match_cart_items,
    parse_tool_result,
    product_candidates,
    select_address,
    select_product,
)


def test_swiggy_failure_is_not_treated_as_product_data():
    with pytest.raises(SwiggyToolError):
        parse_tool_result({'structuredContent': {'success': False, 'error': {'message': 'Unavailable'}}})


@pytest.mark.parametrize('payload', [
    {'status': 'error', 'message': 'Something broke'},
    {'status': 'failed'},
    {'status': 'fail'},
    {'status': False},
    {'status': 500},
    {'status': '  FAILURE  ', 'items': []},
    {'status': 'unauthorized'},
    {'status': 'forbidden'},
    {'status': 'denied'},
    {'status': 'invalid'},
    {'status': 'rate_limited'},
    {'status': 'timeout'},
    {'status': 'unavailable'},
])
def test_error_shaped_status_envelope_raises_without_success_key(payload):
    with pytest.raises(SwiggyToolError):
        parse_tool_result({'structuredContent': payload})


@pytest.mark.parametrize('payload', [
    {'deliveryStatus': 'failed'},
    {'orderStatus': 'failed'},
    {'orderStatus': 'failure'},
    {'orderId': 'ord-1', 'status': 'failed'},
])
def test_order_like_failed_delivery_status_is_preserved(payload):
    assert parse_tool_result({'structuredContent': payload}) == {'success': True, 'data': payload}


def test_is_error_true_always_raises():
    with pytest.raises(SwiggyToolError):
        parse_tool_result({'isError': True, 'structuredContent': {'success': True, 'data': {'items': []}}})


def test_direct_structured_delivery_status_is_accepted():
    payload = {'status': 'DELIVERED', 'eta': '10 min'}
    assert parse_tool_result({'structuredContent': payload}) == {'success': True, 'data': payload}


def test_product_ranking_phrase_match_uses_token_boundaries():
    envelope = {'success': True, 'data': {'query': 'oat', 'products': [
        {'displayName': 'Goat Milk', 'inStock': True, 'isAvail': True, 'variations': [
            {'spinId': 'goat-1', 'skuId': 'k1', 'quantityDescription': '500 ml',
             'price': {'offerPrice': 90}, 'isInStockAndAvailable': True},
        ]},
        {'displayName': 'Rolled Oat Pack', 'inStock': True, 'isAvail': True, 'variations': [
            {'spinId': 'oat-1', 'skuId': 'k2', 'quantityDescription': '500 g',
             'price': {'offerPrice': 120}, 'isInStockAndAvailable': True},
        ]},
    ]}}
    ranked = product_candidates(envelope, limit=2)
    assert [c.spin_id for c in ranked] == ['oat-1', 'goat-1']


def test_success_true_overrides_error_shaped_status_field():
    payload = {'success': True, 'status': 'error', 'data': {'items': []}}
    assert parse_tool_result({'structuredContent': payload}) == payload


def test_direct_structured_address_data_is_accepted():
    payload = {'addresses': [], 'pagination': {'total': 0, 'hasMore': False}, 'resolution': {}}
    assert parse_tool_result({'structuredContent': payload}) == {'success': True, 'data': payload}


def test_returns_only_in_stock_product_with_pack_and_price():
    result = {'success': True, 'data': {'products': [
        {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
            {'quantityDescription': '500 ml', 'price': {'offerPrice': 28}, 'isInStockAndAvailable': True},
        ]},
    ]}}
    assert select_product(result) == 'Milk — 500 ml — ₹28'


def test_incomplete_available_item_is_an_error_not_a_no_match():
    result = {'success': True, 'data': {'products': [
        {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
            {'quantityDescription': '500 ml', 'price': {}, 'isInStockAndAvailable': True},
        ]},
    ]}}
    with pytest.raises(SwiggyToolError):
        select_product(result)


def test_available_product_without_variants_is_an_error():
    result = {'success': True, 'data': {'products': [
        {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': []},
    ]}}
    with pytest.raises(SwiggyToolError):
        select_product(result)


def test_no_products_is_no_match():
    assert select_product({'success': True, 'data': {'products': []}}) is None


def test_only_single_saved_address_is_selected_automatically():
    envelope = {'success': True, 'data': {'addresses': [{'id': 'address-1', 'addressLine': 'Synthetic address'}],
                                          'pagination': {'total': 1, 'hasMore': False},
                                          'resolution': {'defaultAddressId': 'address-1'}}}
    assert select_address(envelope) == 'address-1'
    envelope['data']['pagination']['total'] = 2
    assert select_address(envelope) is None


def test_multiple_addresses_offer_only_valid_choices():
    envelope = {'success': True, 'data': {'addresses': [
        {'id': 'address-1', 'addressLine': 'Synthetic street 1'},
        {'id': 'address-2', 'addressLine': 'Synthetic street 2'},
    ], 'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}
    assert address_choices(envelope) == [('address-1', 'Synthetic street 1'), ('address-2', 'Synthetic street 2')]


def test_verified_default_selected_from_multiple_addresses():
    envelope = {'success': True, 'data': {'addresses': [
        {'id': 'address-1', 'addressLine': 'Synthetic street 1'},
        {'id': 'address-2', 'addressLine': 'Synthetic street 2'},
    ], 'pagination': {'total': 2, 'hasMore': False}, 'resolution': {'defaultAddressId': 'address-2'}}}
    assert select_address(envelope) == 'address-2'


def test_sole_address_selected_without_default():
    envelope = {'success': True, 'data': {'addresses': [{'id': 'address-1', 'addressLine': 'Synthetic street'}],
                                          'pagination': {'total': 1, 'hasMore': False}, 'resolution': {}}}
    assert select_address(envelope) == 'address-1'


def test_unknown_default_is_not_selected():
    envelope = {'success': True, 'data': {'addresses': [{'id': 'address-1', 'addressLine': 'Synthetic street'}],
                                          'pagination': {'total': 1, 'hasMore': False},
                                          'resolution': {'defaultAddressId': 'unknown'}}}
    with pytest.raises(SwiggyToolError):
        select_address(envelope)


def test_multiple_addresses_without_default_are_ambiguous():
    envelope = {'success': True, 'data': {'addresses': [
        {'id': 'address-1', 'addressLine': 'Synthetic street 1'},
        {'id': 'address-2', 'addressLine': 'Synthetic street 2'},
    ], 'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}
    assert select_address(envelope) is None


def test_match_cart_items_exact_and_simple_plurals_only():
    items = [
        {'itemName': 'Eggless Mayo', 'itemVariant': '250 g'},
        {'itemName': 'Farm Fresh Egg', 'itemVariant': '6 pcs'},
        {'itemName': 'Basmati Rice', 'itemVariant': '1 kg'},
        {'itemName': 'Orange Juice', 'itemVariant': '1 L'},
        {'itemName': 'Amul Taaza Milk', 'itemVariant': '500 ml'},
        {'itemName': 'Fresh Tomatoes', 'itemVariant': '500 g'},
        {'itemName': 'Blue Berries', 'itemVariant': '125 g'},
    ]
    assert [i['itemName'] for i in match_cart_items(items, 'egg')] == ['Farm Fresh Egg']
    assert [i['itemName'] for i in match_cart_items(items, 'eggs')] == ['Farm Fresh Egg']
    assert match_cart_items(items, 'ice') == []
    assert [i['itemName'] for i in match_cart_items(items, 'milk')] == ['Amul Taaza Milk']
    assert [i['itemName'] for i in match_cart_items(items, 'tomato')] == ['Fresh Tomatoes']
    assert [i['itemName'] for i in match_cart_items(items, 'tomatoes')] == ['Fresh Tomatoes']
    assert [i['itemName'] for i in match_cart_items(items, 'berry')] == ['Blue Berries']
    assert [i['itemName'] for i in match_cart_items(items, 'berries')] == ['Blue Berries']
    assert match_cart_items(items, '   ') == []
    assert match_cart_items(items, None) == []


def _product(name, spin_id, pack, price, *, in_stock=True):
    return {
        'displayName': name,
        'inStock': in_stock,
        'isAvail': in_stock,
        'variations': [{
            'spinId': spin_id,
            'skuId': f'sku-{spin_id}',
            'quantityDescription': pack,
            'price': {'offerPrice': price},
            'isInStockAndAvailable': in_stock,
        }],
    }


def test_product_candidates_ranks_exact_tokens_and_canonical_pack_sizes():
    envelope = {
        'success': True,
        'data': {
            'query': 'Amul Taaza 1L',
            'products': [
                _product('Amul Taaza Milk', 'p-500', '500 ml', 28),
                _product('Mother Dairy Milk', 'p-md1l', '1 L', 56),
                _product('Amul Taaza Toned Milk', 'p-1000', '1000 ml', 54),
                _product('Amul Taaza Milk', 'p-1l', '1 L', 54),
            ],
            'similarProducts': [
                _product('Amul Taaza Milk', 'p-sim', '1 L', 1),
            ],
        },
    }
    ranked = product_candidates(envelope, limit=3)
    assert [c.spin_id for c in ranked] == ['p-1000', 'p-1l', 'p-500']
    assert 'p-sim' not in {c.spin_id for c in ranked}


def test_product_candidates_explicit_query_overrides_data_query_and_handles_decimals_and_packs():
    envelope = {
        'success': True,
        'data': {
            'query': 'unrelated',
            'products': [
                _product('Soda', 's-1', '500 ml', 30),
                _product('Soda', 's-2', '1500 ml', 70),
                _product('Eggs', 'e-1', 'Pack of 12', 90),
                _product('Eggs', 'e-2', 'Pack of 6', 50),
                _product('Flour', 'f-1', '500 g', 35),
                _product('Flour', 'f-2', '1000 g', 65),
            ],
        },
    }
    assert [c.spin_id for c in product_candidates(envelope, limit=2, query='soda 1.5l')] == ['s-2', 's-1']
    assert [c.spin_id for c in product_candidates(envelope, limit=2, query='eggs 6 pcs')] == ['e-2', 'e-1']
    assert [c.spin_id for c in product_candidates(envelope, limit=2, query='flour 1kg')] == ['f-2', 'f-1']


def test_product_candidates_preserves_swiggy_order_on_ties_and_without_query():
    envelope = {
        'success': True,
        'data': {
            'products': [
                _product('Milk A', 'm-1', '500 ml', 28),
                _product('Milk B', 'm-2', '1 L', 54),
                _product('Milk C', 'm-3', '500 ml', 30),
            ],
        },
    }
    assert [c.spin_id for c in product_candidates(envelope, limit=3)] == ['m-1', 'm-2', 'm-3']
    assert [c.spin_id for c in product_candidates(envelope, limit=3, query='milk')] == ['m-1', 'm-2', 'm-3']


def test_product_candidates_ranks_candidate_beyond_limit_into_top_results():
    envelope = {
        'success': True,
        'data': {
            'products': [
                _product('Amul Taaza Milk', 'm-1', '200 ml', 15),
                _product('Amul Taaza Milk', 'm-2', '250 ml', 18),
                _product('Amul Taaza Milk', 'm-3', '500 ml', 28),
                _product('Amul Taaza Milk', 'm-4', '1 L', 54),
            ],
        },
    }
    ranked = product_candidates(envelope, limit=2, query='Amul Taaza 1L')
    assert [c.spin_id for c in ranked] == ['m-4', 'm-1']
