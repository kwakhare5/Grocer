import pytest
from pydantic import JsonValue, ValidationError

from grocer_backend.cart import CartQuantity, CartSnapshot, SwiggyCart


def item(*, quantity: int = 2, store: str = "store-a") -> dict[str, JsonValue]:
    return {
        "spinId": "spin-milk", "skuId": "sku-500ml", "itemName": "Milk", "itemVariant": "500 ml",
        "storeId": store, "quantity": quantity, "isInStockAndAvailable": True,
    }


def populated_cart() -> dict[str, JsonValue]:
    return {
        "selectedAddress": "selected-address",
        "selectedAddressDetails": {
            "id": "selected-address", "category": "Home",
            "address": "private address", "mobile": "private mobile",
        },
        "items": [item()],
        "cartTotalAmount": "₹107",
        "billBreakdown": {
            "lineItems": [
                {"label": "Item total", "value": "₹100"},
                {"label": "Handling fee", "value": "₹12"},
                {"label": "Discount", "value": "-₹5"},
                {"label": "Delivery fee", "value": "FREE"},
            ],
            "toPay": {"label": "To pay", "value": "107.00"},
        },
    }


def test_provider_bill_uses_all_lines_and_keeps_private_address_details_out():
    cart = CartSnapshot.model_validate(populated_cart())

    assert cart.bill_reply() == (
        "Swiggy cart • Home\n1. Milk (500 ml) × 2\nItem total: ₹100\nHandling fee: ₹12\n"
        "Discount: -₹5\nDelivery fee: ₹0\nFull total: ₹107"
    )
    assert "private" not in cart.model_dump_json()


def test_payable_total_can_differ_from_cart_amount():
    payload = populated_cart()
    payload["cartTotalAmount"] = "144.00"
    payload["billBreakdown"] = {
        "lineItems": [
            {"label": "Item Total", "value": "₹144.00"},
            {"label": "Delivery Fee", "value": "₹0.00"},
            {"label": "Handling Charge", "value": "₹5.00"},
        ],
        "toPay": {"label": "To Pay", "value": "₹149.00"},
    }
    assert CartSnapshot.model_validate(payload).bill_reply().endswith(
        "Item Total: ₹144\nDelivery Fee: ₹0\nHandling Charge: ₹5\nFull total: ₹149"
    )


def test_partial_bill_is_not_a_full_total():
    payload = populated_cart()
    payload["billBreakdown"] = {
        "lineItems": [{"label": "Milk", "value": "₹100"}],
        "toPay": {"label": "To pay", "value": "108"},
    }
    reply = CartSnapshot.model_validate(payload).bill_reply()
    assert "Full total" not in reply
    assert "Swiggy shows ₹108 payable, but the listed charges do not add up to that amount." in reply


def test_cart_state_detects_changes_and_blocks_lossy_replacements():
    payload = populated_cart()
    current = CartSnapshot.model_validate(payload)
    assert current.safe_to_replace
    payload["items"] = [item(quantity=3)]
    assert current.fingerprint != CartSnapshot.model_validate(payload).fingerprint

    payload["items"] = [item(), item(store="store-b")]
    duplicate = CartSnapshot.model_validate(payload)
    assert not duplicate.safe_to_replace
    assert "Store 2" in duplicate.bill_reply()

    payload["items"] = [{**item(), "isInStockAndAvailable": False}]
    unavailable = CartSnapshot.model_validate(payload)
    assert not unavailable.safe_to_replace
    assert "(unavailable)" in unavailable.bill_reply()

    with pytest.raises(ValidationError):
        CartSnapshot.model_validate({"cartTotalAmount": "0"})


@pytest.mark.asyncio
async def test_replace_serializes_both_item_ids_and_validates_provider_quantity():
    calls = []

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        calls.append((name, arguments))
        return populated_cart()

    cart = SwiggyCart(call)
    observed = await cart.replace(
        "selected-address", [CartQuantity(spin_id="spin-milk", sku_id="sku-500ml", quantity=3)],
    )

    assert observed.acknowledged.quantities[0].quantity == 2
    assert calls == [
        ("update_cart", {
            "selectedAddressId": "selected-address",
            "items": [{"spinId": "spin-milk", "skuId": "sku-500ml", "quantity": 3}],
        }),
    ]


@pytest.mark.asyncio
async def test_clear_acknowledgment_and_no_retry_on_timeout():
    calls = []

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        calls.append((name, arguments))
        if name == "clear_cart":
            return {"verified": None, "acknowledged": True}
        return {"items": [], "cartAbsent": True}

    assert (await SwiggyCart(call).replace("address", [])).acknowledged.items == []
    assert calls == [("clear_cart", {})]

    calls.clear()

    async def disconnect(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        calls.append((name, arguments))
        raise TimeoutError

    with pytest.raises(TimeoutError):
        await SwiggyCart(disconnect).replace("address", [])
    assert calls == [("clear_cart", {})]


def test_native_numeric_store_id_matches_the_same_text_store_id():
    payload = populated_cart()
    payload["items"] = [{**item(), "storeId": 123}]
    numeric = CartSnapshot.model_validate(payload)

    payload["items"] = [item(store="123")]
    assert numeric.fingerprint == CartSnapshot.model_validate(payload).fingerprint
    assert numeric.safe_to_replace
