import pytest

from grocer_backend.cart import CartItem, CartSnapshot
from grocer_backend.products import Pack
from grocer_backend.reorder import ReorderRequest, ReorderUnavailable, plan_reorder


def pack(spin: str, sku: str, *, available: bool = True, price: int = 5125) -> Pack:
    return Pack(
        spin_id=spin, sku_id=sku, name="Milk", brand="", size="500 ml",
        price_paise=price, available=available,
    )


def cart() -> CartSnapshot:
    return CartSnapshot(
        selected_address_id="address",
        items=[
            CartItem(spin_id="milk", sku_id="milk-small", quantity=1, name="Milk"),
            CartItem(spin_id="bread", sku_id="bread-large", quantity=3, name="Bread"),
        ],
    )


def test_reorder_uses_current_price_and_merges_exact_pack_without_removing_existing_lines():
    requested = [
        ReorderRequest(label="Previously ordered milk", quantity=1, identity=("milk", "milk-small")),
        ReorderRequest(label="Previously ordered milk", quantity=2, identity=("milk", "milk-small")),
        ReorderRequest(label="Cheese", quantity=1, identity=("cheese", "cheese-small")),
    ]
    offers = [pack("milk", "milk-small"), pack("cheese", "cheese-small", available=False)]
    preview = plan_reorder(requested, offers, offer_address_id="address", cart=cart())

    assert "Milk (500 ml) × 3 at ₹51.25 each" in preview.reply()
    assert "Cheese × 1 — the exact pack is unavailable" in preview.reply()
    assert "milk-small" not in preview.reply()
    fresh = plan_reorder(requested, offers, offer_address_id="address", cart=cart())
    merged = preview.quantities_after_acceptance(fresh)
    assert [(line.identity, line.quantity) for line in merged] == [
        (("milk", "milk-small"), 4),
        (("bread", "bread-large"), 3),
    ]


def test_reorder_does_not_infer_missing_ids_or_match_names_or_conflicting_prices():
    requested = [
        ReorderRequest(label="Milk", quantity=1, identity=("milk", "milk-large")),
        ReorderRequest(label="Milk", quantity=1),
        ReorderRequest(label="Milk", quantity=1, identity=("milk", "milk-small")),
    ]
    offers = [pack("milk", "milk-small"), pack("milk", "milk-small", price=3900)]
    preview = plan_reorder(requested, offers, offer_address_id="address", cart=cart())

    assert not preview.available
    assert [line.reason for line in preview.skipped] == [
        "the exact pack did not appear in current results",
        "Swiggy did not identify the exact pack",
        "Swiggy returned conflicting details for the pack",
    ]
    with pytest.raises(ReorderUnavailable, match="no items"):
        preview.quantities_after_acceptance(preview)


def test_changed_price_or_cart_invalidates_acceptance_and_wrong_address_cannot_be_merged():
    requested = [ReorderRequest(label="Milk", quantity=2, identity=("milk", "milk-small"))]
    offers = [pack("milk", "milk-small")]
    preview = plan_reorder(requested, offers, offer_address_id="address", cart=cart())
    repriced = plan_reorder(requested, [pack("milk", "milk-small", price=6199)], offer_address_id="address", cart=cart())

    updated_cart = cart()
    updated_cart.items[1].quantity += 1
    updated = plan_reorder(requested, offers, offer_address_id="address", cart=updated_cart)
    for fresh in (repriced, updated):
        with pytest.raises(ReorderUnavailable, match="cart or reorder offers changed"):
            preview.quantities_after_acceptance(fresh)

    with pytest.raises(ReorderUnavailable, match="different delivery addresses"):
        plan_reorder(requested, offers, offer_address_id="work", cart=cart())
