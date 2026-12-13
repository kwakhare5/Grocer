from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from grocer_backend.cart import CartSnapshot
from grocer_backend.checkout_approval import (
    CheckoutAboveLimit,
    CheckoutReview,
    CheckoutUnavailable,
    issue_checkout_approval,
    matches_checkout_tap,
)

NOW = datetime(2026, 12, 11, 12, tzinfo=UTC)
SHOPPER = b"s" * 32
SECRET = b"x" * 32


def review(
    *,
    amount: str = "1000.00",
    fees: tuple[tuple[str, str], ...] = (("Item total", "995"), ("Handling fee", "5")),
    quantity: int = 2,
    store_id: str = "store-a",
    address_id: str = "delivery-address",
    available: bool = True,
) -> CheckoutReview:
    cart = CartSnapshot.model_validate({
        "items": [{
            "spinId": "spin", "skuId": "sku", "quantity": quantity, "storeId": store_id,
            "itemName": "Milk", "itemVariant": "1 L", "isInStockAndAvailable": available,
        }],
        "selectedAddress": address_id,
        "billBreakdown": {
            "lineItems": [{"label": label, "value": value} for label, value in fees],
            "toPay": {"label": "To pay", "value": amount},
        },
    })
    return CheckoutReview(
        cart=cart,
        address_id="delivery-address",
        address_line="Test delivery line",
        connection_generation="generation-a",
        upi_app_id="gpay://upi/",
        available_upi_app_ids=frozenset({"gpay://upi/", "phonepe://"}),
        qr_available=True,
    )


def test_tap_binds_current_bill_shopper_and_connection_for_ten_minutes():
    current = review()
    issued = issue_checkout_approval(current, shopper_hash=SHOPPER, secret=SECRET, now=NOW)
    assert issued.payable_paise == 100_000
    assert issued.approval.expires_at == NOW + timedelta(minutes=10)
    assert issued.approval != issue_checkout_approval(current, shopper_hash=SHOPPER, secret=SECRET, now=NOW).approval

    def matches(
        live: CheckoutReview = current,
        *,
        button_id: str = issued.button_id,
        sender: bytes = SHOPPER,
        now: datetime = NOW + timedelta(minutes=9),
    ) -> bool:
        return matches_checkout_tap(
            issued.approval, live, button_id=button_id, shopper_hash=sender, secret=SECRET, now=now,
        )

    assert matches()
    assert not matches(button_id="yes")
    assert not matches(sender=b"d" * 32)
    assert not matches(now=NOW - timedelta(seconds=1))
    assert not matches(now=NOW + timedelta(minutes=10))
    assert not matches(review(quantity=3))
    assert not matches(review(store_id="store-b"))
    assert not matches(review(fees=(("Item total", "990"), ("Handling fee", "10"))))
    assert not matches(review(amount="999", fees=(("Item total", "994"), ("Handling fee", "5"))))
    assert not matches(replace(current, address_line="Different address with the same provider ID"))
    assert not matches(replace(current, connection_generation="generation-b"))
    assert not matches(replace(current, upi_app_id="phonepe://"))
    assert not matches(replace(current, available_upi_app_ids=frozenset()))


def test_only_complete_eligible_bills_can_get_an_approval():
    def issue(live: CheckoutReview):
        return issue_checkout_approval(live, shopper_hash=SHOPPER, secret=SECRET, now=NOW)

    with pytest.raises(CheckoutAboveLimit):
        issue(review(amount="1000.01", fees=(("Item total", "995.01"), ("Handling fee", "5"))))
    for invalid in (
        review(amount="999.99"),
        review(available=False),
        review(address_id="other-address"),
        replace(review(), address_line=""),
        replace(review(), upi_app_id=None, qr_available=False),
        replace(review(), upi_app_id="unavailable-app"),
        replace(review(), connection_generation=""),
    ):
        with pytest.raises(CheckoutUnavailable):
            issue(invalid)
