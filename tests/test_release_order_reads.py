import pytest
from pydantic import JsonValue
from test_order_history import detail, summary

from grocer_backend.order_history import SwiggyOrderHistory


@pytest.mark.asyncio
async def test_numbered_detail_follows_displayed_order_after_history_changes():
    calls: list[tuple[str, dict[str, JsonValue]]] = []

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        calls.append((name, arguments))
        if name == "get_order_details":
            return detail("second")
        ids = ["new", "first", "second"] if len(calls) > 1 else ["first", "second"]
        return {"orders": [summary(order_id) for order_id in ids], "hasMore": False}

    reader = SwiggyOrderHistory(call)
    shown = await reader.reply()
    assert shown.displayed_order_ids == ("first", "second")
    selected = await reader.reply("the second one", displayed_order_ids=shown.displayed_order_ids)
    assert "Milk 1 L" in selected.text
    assert calls[-1] == ("get_order_details", {"orderId": "second"})


@pytest.mark.asyncio
async def test_stale_and_ungrounded_order_references_make_no_detail_call():
    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        assert name == "get_orders"
        return {"orders": [summary("new")], "hasMore": False}

    reader = SwiggyOrderHistory(call)
    stale = await reader.reply("that one", displayed_order_ids=("old",))
    ungrounded = await reader.reply("another-user-order")
    ambiguous = await reader.reply("that one", displayed_order_ids=("first", "second"))
    assert "couldn’t verify" in stale.text
    assert "Which order" in ungrounded.text
    assert "Which order" in ambiguous.text

@pytest.mark.asyncio
async def test_tracking_uses_matching_order_and_address_and_keeps_eta_private():
    from grocer_backend.tracking import SwiggyTracking

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        if name == "get_orders":
            assert arguments["activeOnly"] is True
            order = {**summary("verified-order"), "isActive": True, "currentStatus": "PACKING"}
            return {"orders": [order], "hasMore": False}
        assert name == "get_delivery_status"
        assert arguments == {"orderId": "verified-order", "addressId": "provider-address-secret"}
        return {
            "orderId": "verified-order",
            "deliveryBy": 1_800_000_540_000,
            "serverNow": 1_800_000_000_000,
            "statusText": "OUT_FOR_DELIVERY",
            "pollIntervalSec": 60,
            "location": "Private Street",
        }

    reply = await SwiggyTracking(call).reply()
    assert "Out for delivery" in reply.text
    assert "9 minutes" in reply.text
    assert "Private Street" not in reply.text
    assert "verified-order" not in reply.text
    assert reply.displayed_order_ids == ("verified-order",)


@pytest.mark.parametrize("missing_address", [True, False])
@pytest.mark.asyncio
async def test_tracking_falls_back_to_confirmed_history_when_live_status_unavailable(missing_address):
    from grocer_backend.tracking import SwiggyTracking

    async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
        if name == "get_orders":
            order = {**summary(), "isActive": True, "currentStatus": "PACKING"}
            if missing_address:
                order.pop("deliveryAddress")
            return {"orders": [order], "hasMore": False}
        assert not missing_address
        return {
            "orderId": "somebody-else",
            "deliveryBy": None,
            "serverNow": 1_800_000_000_000,
            "statusText": "DELIVERED",
            "pollIntervalSec": 60,
        }

    reply = await SwiggyTracking(call).reply()
    assert "Packing" in reply.text
    assert "Live ETA unavailable" in reply.text
    assert "Delivered" not in reply.text


def test_order_read_context_distinguishes_tracking_from_history_follow_up():
    from grocer_backend.order_history import OrderReadRequest, order_read_request

    assert order_read_request("Could I see my past orders?") == OrderReadRequest("history")
    assert order_read_request("Could I see my cart?") is None
    assert order_read_request("Where is my delivery?") == OrderReadRequest("tracking")
    assert order_read_request("the second one") is None
    assert order_read_request(
        "the second one", has_displayed_orders=True, displayed_kind="tracking",
    ) == OrderReadRequest("tracking", "the second one")
