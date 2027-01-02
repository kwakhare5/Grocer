import copy

import pytest

from app.checkout_rules import (
    DEFAULT_BUDGET_CAP_PAISE,
    CheckoutBlockedError,
    check_budget,
    compute_cart_fingerprint,
    format_paise,
    parse_budget_cap_paise,
    parse_inr_to_paise,
    verify_checkout_bill,
)


def _valid_cart(**overrides):
    data = {
        'items': [{
            'spinId': 'spin-1',
            'skuId': 'sku-1',
            'itemName': 'Amul Taaza',
            'itemVariant': '1 L',
            'quantity': 2,
            'isInStockAndAvailable': True,
            'discountedFinalPrice': 140,
        }],
        'billBreakdown': {
            'lineItems': [
                {'label': 'Item Total', 'value': '₹140'},
                {'label': 'Handling Fee', 'value': '₹5.50'},
                {'label': 'Delivery Partner Fee', 'value': 'FREE'},
            ],
            'toPay': {'label': 'To Pay', 'value': '₹145.50'},
        },
        'cartTotalAmount': '145.50',
    }
    data.update(overrides)
    return {'success': True, 'data': data}


@pytest.mark.parametrize(('raw', 'expected'), [
    (0, 0),
    (249, 24900),
    (249.5, 24950),
    ('₹249', 24900),
    ('₹249.50', 24950),
    ('₹1,000.00', 100000),
    ('₹1,00,000.25', 10000025),
    ('Rs. 99.5', 9950),
    ('INR 1000', 100000),
    ('145.50', 14550),
])
def test_parse_inr_to_paise_accepts_valid_values(raw, expected):
    assert parse_inr_to_paise(raw) == expected


@pytest.mark.parametrize('raw', [
    None,
    True,
    False,
    -1,
    -0.5,
    float('nan'),
    float('inf'),
    '',
    '   ',
    '-₹10',
    '$10',
    'FREE',
    'N/A',
    'null',
    '10.123',
    '1,2',
    '100,00',
    '100 + 20',
])
def test_parse_inr_to_paise_rejects_invalid_values(raw):
    assert parse_inr_to_paise(raw) is None


def test_budget_cap_defaults_and_fails_closed():
    assert parse_budget_cap_paise(None) == DEFAULT_BUDGET_CAP_PAISE
    assert parse_budget_cap_paise('') == 100_000
    assert parse_budget_cap_paise('₹1,500.00') == 150_000
    for bad in ('0', '-100', 'abc', 'NaN', '100.123', True, '21474836.48'):
        with pytest.raises(ValueError):
            parse_budget_cap_paise(bad)
    assert parse_budget_cap_paise('21474836.47') == 2_147_483_647


def test_check_budget_enforces_exact_boundary():
    assert check_budget(100_000) == (True, None)
    allowed, msg = check_budget(100_001)
    assert allowed is False
    assert '₹1,000.01' in msg
    assert '₹1,000' in msg
    assert check_budget(100, cap_paise=0)[0] is False
    assert check_budget(-1, cap_paise=100_000)[0] is False


def test_verify_checkout_bill_succeeds_and_allows_free_delivery_line():
    bill = verify_checkout_bill(_valid_cart())
    assert bill.to_pay_paise == 14550
    assert bill.to_pay_display == '₹145.50'
    assert bill.item_count == 2
    assert ('Delivery Partner Fee', 'FREE') in bill.bill_lines
    assert format_paise(100_000) == '₹1,000'


def test_verify_checkout_bill_blocks_empty_out_of_stock_missing_fees_and_mismatches():
    with pytest.raises(CheckoutBlockedError, match='empty'):
        verify_checkout_bill(_valid_cart(items=[]))

    oos_cart = _valid_cart()
    oos_cart['data']['items'][0]['isInStockAndAvailable'] = False
    with pytest.raises(CheckoutBlockedError, match='out of stock'):
        verify_checkout_bill(oos_cart)

    missing_fee = _valid_cart()
    missing_fee['data']['billBreakdown']['lineItems'].append({'label': 'Surge Fee', 'value': 'N/A'})
    with pytest.raises(CheckoutBlockedError, match='Surge Fee'):
        verify_checkout_bill(missing_fee)

    missing_to_pay = _valid_cart()
    missing_to_pay['data']['billBreakdown']['toPay'] = {}
    with pytest.raises(CheckoutBlockedError, match='payable total'):
        verify_checkout_bill(missing_to_pay)

    mismatch = _valid_cart(cartTotalAmount='146.00')
    with pytest.raises(CheckoutBlockedError, match='inconsistent totals'):
        verify_checkout_bill(mismatch)

    no_bill = _valid_cart()
    del no_bill['data']['billBreakdown']
    with pytest.raises(CheckoutBlockedError, match='bill breakdown'):
        verify_checkout_bill(no_bill)

    zero_price = _valid_cart()
    zero_price['data']['items'][0]['discountedFinalPrice'] = 0
    with pytest.raises(CheckoutBlockedError, match='verified price'):
        verify_checkout_bill(zero_price)

    zero_to_pay = _valid_cart()
    zero_to_pay['data']['billBreakdown']['toPay']['value'] = '₹0'
    zero_to_pay['data']['cartTotalAmount'] = '0'
    with pytest.raises(CheckoutBlockedError, match='payable total'):
        verify_checkout_bill(zero_to_pay)


def test_verify_checkout_bill_accepts_cart_without_cart_total_amount():
    cart = _valid_cart()
    del cart['data']['cartTotalAmount']
    bill = verify_checkout_bill(cart)
    assert bill.to_pay_paise == 14550


def test_cart_fingerprint_is_order_independent_and_sensitive_to_every_field():
    cart_a = _valid_cart()
    cart_b = copy.deepcopy(cart_a)
    second = {
        'spinId': 'spin-2',
        'skuId': 'sku-2',
        'itemName': 'Bread',
        'quantity': 1,
        'isInStockAndAvailable': True,
        'discountedFinalPrice': 40,
    }
    cart_a['data']['items'].append(second)
    cart_b['data']['items'].insert(0, second)
    bill_a = verify_checkout_bill(cart_a)
    bill_b = verify_checkout_bill(cart_b)

    fp_a = compute_cart_fingerprint(bill_a, 'addr-1', 'COD', ('conn', 1))
    fp_b = compute_cart_fingerprint(bill_b, 'addr-1', 'COD', ('conn', 1))
    assert fp_a == fp_b
    assert len(fp_a) == 64

    # Address change
    assert compute_cart_fingerprint(bill_a, 'addr-2', 'COD', ('conn', 1)) != fp_a
    # Payment option change
    assert compute_cart_fingerprint(bill_a, 'addr-1', 'UPI', ('conn', 1)) != fp_a
    # Snapshot change
    assert compute_cart_fingerprint(bill_a, 'addr-1', 'COD', ('conn', 2)) != fp_a

    # Quantity change
    qty_changed = copy.deepcopy(cart_a)
    qty_changed['data']['items'][0]['quantity'] = 3
    assert compute_cart_fingerprint(verify_checkout_bill(qty_changed), 'addr-1', 'COD', ('conn', 1)) != fp_a

    # Price change
    price_changed = copy.deepcopy(cart_a)
    price_changed['data']['items'][0]['discountedFinalPrice'] = 141
    assert compute_cart_fingerprint(verify_checkout_bill(price_changed), 'addr-1', 'COD', ('conn', 1)) != fp_a

    # Total change
    total_changed = copy.deepcopy(cart_a)
    total_changed['data']['billBreakdown']['toPay']['value'] = '₹146.50'
    total_changed['data']['cartTotalAmount'] = '146.50'
    assert compute_cart_fingerprint(verify_checkout_bill(total_changed), 'addr-1', 'COD', ('conn', 1)) != fp_a

    # Net-zero fee shift (same total, different bill_lines)
    fee_shifted = copy.deepcopy(cart_a)
    fee_shifted['data']['billBreakdown']['lineItems'][1]['value'] = '₹10.50'
    fee_shifted['data']['billBreakdown']['lineItems'].append({'label': 'Platform Fee', 'value': '₹0'})
    assert compute_cart_fingerprint(verify_checkout_bill(fee_shifted), 'addr-1', 'COD', ('conn', 1)) != fp_a

    # Reordered identical bill_lines keep the same fingerprint
    reordered = copy.deepcopy(cart_a)
    reordered['data']['billBreakdown']['lineItems'].reverse()
    assert compute_cart_fingerprint(verify_checkout_bill(reordered), 'addr-1', 'COD', ('conn', 1)) == fp_a
