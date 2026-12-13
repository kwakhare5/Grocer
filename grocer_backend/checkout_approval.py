"""Validate a checkout review and match it to a verified WhatsApp button tap."""

import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import ValidationError

from grocer_backend.cart import CartSnapshot, _Bill, _paise, _text

CHECKOUT_LIMIT_PAISE = 100_000
APPROVAL_LIFETIME = timedelta(minutes=10)
BUTTON_ID = re.compile(r"checkout:[a-f0-9]{32}")


class CheckoutUnavailable(ValueError):
    """Swiggy's current cart, address, bill or payment choice cannot be approved."""


class CheckoutAboveLimit(CheckoutUnavailable):
    """The complete payable amount exceeds the checkout limit."""


@dataclass(frozen=True, slots=True)
class CheckoutReview:
    """Live provider facts for the exact checkout shown to the shopper."""

    cart: CartSnapshot
    address_id: str = field(repr=False)
    address_line: str = field(repr=False)
    connection_generation: str = field(repr=False)
    upi_app_id: str | None  # None means the shopper chose the offered scan-QR flow.
    available_upi_app_ids: frozenset[str]
    qr_available: bool
    qr_option_id: str | None = field(default=None, repr=False)
    payment_label: str | None = None


@dataclass(frozen=True, slots=True)
class CheckoutApproval:
    """Persist with the shopper's approval record, without storing the review."""

    button_digest: bytes = field(repr=False)
    review_digest: bytes = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedCheckoutApproval:
    button_id: str = field(repr=False)
    approval: CheckoutApproval
    payable_paise: int


def _review_digest(
    review: CheckoutReview, shopper_hash: bytes, secret: bytes,
) -> tuple[bytes, int]:
    if len(shopper_hash) != 32 or len(secret) < 32:
        raise ValueError("Configure a checkout signing secret and a verified shopper hash.")
    cart = review.cart
    if (
        not review.connection_generation.strip()
        or not review.address_id.strip()
        or cart.address_id != review.address_id
        or not review.address_line.strip()
        or cart.cart_absent
        or not cart.items
        or not cart.safe_to_replace
        or any(item.available is not True or not item.label for item in cart.items)
    ):
        raise CheckoutUnavailable("Refresh the available cart and its delivery address.")
    if review.upi_app_id is None:
        if not review.qr_available:
            raise CheckoutUnavailable("Swiggy did not offer UPI QR for this cart.")
    elif not review.upi_app_id.strip() or review.upi_app_id not in review.available_upi_app_ids:
        raise CheckoutUnavailable("Swiggy did not offer the selected UPI app for this cart.")

    try:
        bill = _Bill.model_validate(cart.raw_bill)
    except ValidationError as error:
        raise CheckoutUnavailable("Swiggy did not provide a complete bill.") from error
    charges: list[tuple[str, int]] = []
    for line in bill.line_items:
        label, amount = _text(line.label), _paise(line.value)
        if not label or amount is None:
            raise CheckoutUnavailable("Swiggy did not provide a complete bill.")
        charges.append((label, amount))
    total = _paise(bill.to_pay.value) if bill.to_pay else None
    if total is None or total <= 0 or not charges or sum(amount for _, amount in charges) != total:
        raise CheckoutUnavailable("Swiggy did not provide a complete payable bill.")
    if total > CHECKOUT_LIMIT_PAISE:
        raise CheckoutAboveLimit("This bill exceeds the checkout limit.")

    details = json.dumps(
        (
            review.connection_generation,
            review.address_id,
            review.address_line,
            [(item.state, item.label) for item in cart.items],
            charges,
            total,
            review.upi_app_id,
            review.qr_option_id,
            review.payment_label,
        ),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hmac.digest(secret, b"checkout-review:v1\0" + shopper_hash + details, "sha256")
    return digest, total


def issue_checkout_approval(
    review: CheckoutReview, *, shopper_hash: bytes, secret: bytes, now: datetime,
) -> IssuedCheckoutApproval:
    if now.utcoffset() is None:
        raise ValueError("Checkout approval requires a timezone-aware clock.")
    digest, total = _review_digest(review, shopper_hash, secret)
    button_id = f"checkout:{secrets.token_hex(16)}"
    approval = CheckoutApproval(hashlib.sha256(button_id.encode()).digest(), digest, now + APPROVAL_LIFETIME)
    return IssuedCheckoutApproval(button_id, approval, total)


def matches_checkout_tap(
    approval: CheckoutApproval,
    current: CheckoutReview,
    *,
    button_id: str,
    shopper_hash: bytes,
    secret: bytes,
    now: datetime,
) -> bool:
    """Only pass IDs from verified button events, then atomically claim a match in PostgreSQL."""
    if (
        now.utcoffset() is None
        or approval.expires_at.utcoffset() is None
        or not approval.expires_at - APPROVAL_LIFETIME <= now < approval.expires_at
        or BUTTON_ID.fullmatch(button_id) is None
        or not hmac.compare_digest(hashlib.sha256(button_id.encode()).digest(), approval.button_digest)
    ):
        return False
    try:
        digest, _ = _review_digest(current, shopper_hash, secret)
    except CheckoutUnavailable:
        return False
    return hmac.compare_digest(digest, approval.review_digest)
