"""Strict checkout bill verification, spending limit, and cart check code rules."""

import hashlib
import json
import math
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

DEFAULT_BUDGET_CAP_PAISE = 100_000  # ₹1,000.00
MAX_BUDGET_CAP_PAISE = 2_147_483_647  # Postgres INTEGER max

_INR_RE = re.compile(
    r'^(?:₹|rs\.?\s*|inr\s+)?\s*(\d+(?:,\d{2,3})*)(?:\.(\d{1,2}))?$',
    re.IGNORECASE,
)


class CheckoutBlockedError(Exception):
    """Raised when a cart or bill fails a pre-checkout verification rule."""


@dataclass(frozen=True)
class VerifiedCartBill:
    to_pay_paise: int
    to_pay_display: str
    items: tuple[dict, ...]
    item_count: int
    bill_lines: tuple[tuple[str, str], ...]


def format_paise(paise):
    if isinstance(paise, bool) or type(paise) is not int or paise < 0:
        raise ValueError('Amount must be a non-negative integer in paise')
    rupees, rem = divmod(paise, 100)
    if rem == 0:
        return f'₹{rupees:,}'
    return f'₹{rupees:,}.{rem:02d}'


def _valid_comma_grouping(digits):
    if ',' not in digits:
        return True
    parts = digits.split(',')
    if len(parts[-1]) != 3 or len(parts[0]) == 0 or len(parts[0]) > 3:
        return False
    return all(len(part) in (2, 3) for part in parts[1:-1])


def parse_inr_to_paise(value):
    """Parse a strict non-negative INR amount into integer paise, or return None."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value * 100 if value >= 0 else None
    if isinstance(value, float):
        if not math.isfinite(value) or value < 0:
            return None
        try:
            dec = Decimal(str(value))
        except InvalidOperation:
            return None
        exponent = dec.as_tuple().exponent
        if not isinstance(exponent, int) or exponent < -2:
            return None
        return int(dec * 100)
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 40:
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            return None
        match = _INR_RE.fullmatch(cleaned)
        if not match:
            return None
        digits, frac = match.group(1), match.group(2)
        if not _valid_comma_grouping(digits):
            return None
        plain = digits.replace(',', '')
        if frac is not None:
            plain = f'{plain}.{frac}'
        try:
            dec = Decimal(plain)
        except InvalidOperation:
            return None
        if dec < 0:
            return None
        return int(dec * 100)
    return None


def parse_budget_cap_paise(raw_value=None):
    """Parse a positive INR spending limit env value into integer paise (fail-closed)."""
    if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
        return DEFAULT_BUDGET_CAP_PAISE
    paise = parse_inr_to_paise(raw_value)
    if paise is None or paise <= 0 or paise > MAX_BUDGET_CAP_PAISE:
        raise ValueError('Spending limit must be a positive INR amount')
    return paise


def _verified_fee_line_value(raw_value):
    if isinstance(raw_value, str) and raw_value.strip().upper() == 'FREE':
        return 'FREE'
    paise = parse_inr_to_paise(raw_value)
    if paise is None:
        return None
    return format_paise(paise)


def verify_checkout_bill(envelope):
    """Validate that a Swiggy cart envelope has a complete, consistent, in-stock bill."""
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise CheckoutBlockedError('Swiggy returned an invalid cart. Cannot proceed to checkout.')
    if not items:
        raise CheckoutBlockedError('Your Swiggy cart is empty.')

    normalized_items = []
    for entry in items:
        if not isinstance(entry, dict):
            raise CheckoutBlockedError('Swiggy returned incomplete cart item details. Cannot proceed to checkout.')
        raw_name = entry.get('itemName')
        name = raw_name.strip() if isinstance(raw_name, str) and raw_name.strip() else 'An item'
        if entry.get('isInStockAndAvailable') is not True:
            raise CheckoutBlockedError(f'{name} is out of stock or unavailable. Remove it before checking out.')
        spin_id = entry.get('spinId')
        if not isinstance(spin_id, str) or not spin_id.strip():
            raise CheckoutBlockedError('Swiggy returned incomplete item identifiers. Cannot proceed to checkout.')
        raw_sku = entry.get('skuId')
        if raw_sku is None or raw_sku == '':
            sku_id = None
        elif isinstance(raw_sku, str) and raw_sku.strip():
            sku_id = raw_sku.strip()
        else:
            raise CheckoutBlockedError('Swiggy returned incomplete item identifiers. Cannot proceed to checkout.')
        quantity = entry.get('quantity')
        if isinstance(quantity, bool) or type(quantity) is not int or quantity < 1:
            raise CheckoutBlockedError('Swiggy returned an invalid item quantity. Cannot proceed to checkout.')
        price_paise = parse_inr_to_paise(entry.get('discountedFinalPrice'))
        if price_paise is None or price_paise <= 0:
            raise CheckoutBlockedError(f'Swiggy did not return a verified price for {name}. Cannot proceed to checkout.')
        normalized_items.append({
            'spinId': spin_id.strip(),
            'skuId': sku_id or '',
            'quantity': quantity,
            'pricePaise': price_paise,
            'inStock': True,
        })

    bill = data.get('billBreakdown')
    if not isinstance(bill, dict):
        raise CheckoutBlockedError('Swiggy did not return a complete bill breakdown. Cannot proceed to checkout.')

    raw_lines = bill.get('lineItems')
    if not isinstance(raw_lines, list) or not raw_lines:
        raise CheckoutBlockedError('Swiggy did not return bill fee details. Cannot proceed to checkout.')

    bill_lines = []
    missing_labels = []
    for entry in raw_lines:
        if not isinstance(entry, dict):
            missing_labels.append('unnamed charge')
            continue
        raw_label = entry.get('label')
        if not isinstance(raw_label, str) or not raw_label.strip():
            missing_labels.append('unnamed charge')
            continue
        label = raw_label.strip()
        display_value = _verified_fee_line_value(entry.get('value'))
        if display_value is None:
            missing_labels.append(label)
            continue
        bill_lines.append((label, display_value))

    if missing_labels:
        raise CheckoutBlockedError(
            'Bill details are incomplete (' + ', '.join(missing_labels) + '). Cannot proceed to checkout.'
        )

    to_pay = bill.get('toPay')
    if not isinstance(to_pay, dict):
        raise CheckoutBlockedError('Swiggy did not return the final payable total. Cannot proceed to checkout.')
    to_pay_paise = parse_inr_to_paise(to_pay.get('value'))
    if to_pay_paise is None or to_pay_paise <= 0:
        raise CheckoutBlockedError('Swiggy returned an invalid final payable total. Cannot proceed to checkout.')

    cart_total_raw = data.get('cartTotalAmount')
    if cart_total_raw is not None:
        cart_total_paise = parse_inr_to_paise(cart_total_raw)
        if cart_total_paise is None or cart_total_paise != to_pay_paise:
            raise CheckoutBlockedError(
                'Swiggy returned inconsistent totals between the cart and bill. Cannot proceed to checkout.'
            )

    normalized_items.sort(
        key=lambda item: (item['spinId'], item['skuId'], item['quantity'], item['pricePaise'])
    )
    return VerifiedCartBill(
        to_pay_paise=to_pay_paise,
        to_pay_display=format_paise(to_pay_paise),
        items=tuple(normalized_items),
        item_count=sum(item['quantity'] for item in normalized_items),
        bill_lines=tuple(bill_lines),
    )


def check_budget(to_pay_paise, cap_paise=DEFAULT_BUDGET_CAP_PAISE):
    """Return (allowed, error_message) for the all-in spending limit."""
    if isinstance(cap_paise, bool) or type(cap_paise) is not int or cap_paise <= 0:
        return False, 'Spending limit is invalid. No order was placed.'
    if isinstance(to_pay_paise, bool) or type(to_pay_paise) is not int or to_pay_paise < 0:
        return False, 'Final order total could not be verified. No order was placed.'
    if to_pay_paise > cap_paise:
        return False, (
            f'Total {format_paise(to_pay_paise)} exceeds your {format_paise(cap_paise)} '
            'spending limit. Remove items before checking out.'
        )
    return True, None


def compute_cart_fingerprint(bill, address_id, payment_option, snapshot):
    """Compute a deterministic SHA-256 cart check code for checkout review binding."""
    if not isinstance(bill, VerifiedCartBill):
        raise TypeError('Verified cart bill is required')
    if not isinstance(address_id, str) or not address_id.strip():
        raise ValueError('Address ID is required')
    if not isinstance(payment_option, str) or not payment_option.strip():
        raise ValueError('Payment option is required')
    if snapshot is None:
        raise ValueError('Connection snapshot is required')
    canonical_snapshot = str(snapshot) if not isinstance(snapshot, (tuple, list)) else list(snapshot)
    payload = {
        'items': list(bill.items),
        'billLines': [[label, value] for label, value in sorted(bill.bill_lines)],
        'toPayPaise': bill.to_pay_paise,
        'addressId': address_id.strip(),
        'paymentOption': payment_option.strip(),
        'snapshot': canonical_snapshot,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()
