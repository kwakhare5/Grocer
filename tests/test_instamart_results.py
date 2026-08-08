import pytest

from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    parse_tool_result,
    select_address,
    select_product,
)


def test_swiggy_failure_is_not_treated_as_product_data():
    with pytest.raises(SwiggyToolError):
        parse_tool_result({'structuredContent': {'success': False, 'error': {'message': 'Unavailable'}}})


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
