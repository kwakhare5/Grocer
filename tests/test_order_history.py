"""Exercise the documented Instamart reads with sanitized provider responses."""

import pytest
from pydantic import JsonValue, ValidationError

from grocer_backend.order_history import (
    OrderHistoryUnavailable,
    SwiggyOrderHistory,
    format_order_details,
    format_order_history,
)


def summary(order_id: str = "provider-order-secret") -> dict[str, JsonValue]:
    return {
        "orderId": order_id,
        "orderType": "INSTAMART",
        "status": "DELIVERED",
        "currentStatus": "DELIVERED",
        "isActive": False,
        "createdAt": "2026-12-01T11:00:00+05:30",
        "totalAmount": 150.25,
        "items": [{"name": "Milk 1 L", "quantity": 2, "itemId": "provider-item-secret"}],
        "deliveryAddress": {
            "id": "provider-address-secret",
            "addressLine": "Private Street",
            "phoneNumber": "9000000001",
        },
        "paymentMethod": "UPI",
        "paymentStatus": "PAID",
    }


def detail(order_id: str = "provider-order-secret") -> dict[str, JsonValue]:
    return {
        "orderId": order_id,
        "status": "Delivered",
        "totalBill": 150.25,
        "items": [
            {"name": "Milk 1 L", "quantity": 2, "finalPrice": 144.0, "removed": False},
            {"name": "Spinach", "quantity": 1, "finalPrice": 0, "removed": True},
        ],
        "bill": {
            "lineItems": [{"name": "Handling fee", "amount": "6.25"}],
            "grandTotal": "150.25",
        },
        "hasRefunds": True,
    }


@pytest.mark.asyncio
async def test_order_history_and_detail_only_use_provider_returned_id_and_hide_private_fields():
    calls: list[tuple[str, dict[str, JsonValue]]] = []

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        calls.append((name, arguments))
        if name == "get_orders":
            return {"orders": [summary()], "hasMore": True}
        return detail()

    orders = SwiggyOrderHistory(call)
    history = await orders.list_orders()
    order = history.orders[0]
    assert order.paymentStatus == "PAID"
    assert order.items[0].itemId == "provider-item-secret"
    assert order.deliveryAddress and order.deliveryAddress.id == "provider-address-secret"
    assert order.deliveryAddress.model_dump() == {"id": "provider-address-secret"}
    reply = format_order_history(history)
    assert "1. 1 Dec 2026 · Delivered · ₹150.25" in reply
    assert "more recent orders" in reply
    detailed_reply = format_order_details(await orders.get_details(order))
    assert "Milk 1 L × 2 · ₹144" in detailed_reply
    assert "Spinach × 1 (removed by Swiggy)" in detailed_reply
    assert "Order total: ₹150.25" in detailed_reply
    assert "refund" in detailed_reply
    for private in ("provider-order-secret", "provider-item-secret", "provider-address-secret", "Private Street"):
        assert private not in reply + detailed_reply
    assert calls == [
        ("get_orders", {"count": 5, "orderType": "INSTAMART", "activeOnly": False}),
        ("get_order_details", {"orderId": "provider-order-secret"}),
    ]


@pytest.mark.asyncio
async def test_empty_active_history_is_distinct_from_unknown_or_out_of_scope_data():
    async def empty_active(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        assert name == "get_orders"
        assert arguments == {"count": 10, "orderType": "INSTAMART", "activeOnly": True}
        return {"orders": [], "hasMore": False}

    history = await SwiggyOrderHistory(empty_active).list_orders(count=10, active_only=True)
    assert "no matching Instamart orders" in format_order_history(history)

    async def mixed(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        return {"orders": [{**summary(), "orderType": "FOOD"}], "hasMore": False}

    with pytest.raises(OrderHistoryUnavailable):
        await SwiggyOrderHistory(mixed).list_orders()

    async def invalid(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        return {"orders": [], "hasMore": "false"}

    with pytest.raises(ValidationError):
        await SwiggyOrderHistory(invalid).list_orders()


@pytest.mark.asyncio
async def test_details_reject_response_for_different_order():
    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        if name == "get_orders":
            return {"orders": [summary()], "hasMore": False}
        return detail("another-order")

    reader = SwiggyOrderHistory(call)
    order = (await reader.list_orders()).orders[0]
    with pytest.raises(OrderHistoryUnavailable):
        await reader.get_details(order)
