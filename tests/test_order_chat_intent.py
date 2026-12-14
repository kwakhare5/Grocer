"""Signed order reads through the conversational interpretation route."""

import json

import httpx
import pytest
import test_connect_handoff
from test_connect_handoff import exchange
from test_prose import OrderReads, connect

local_app = test_connect_handoff.local_app


class OrderChat(OrderReads):
    def __init__(self):
        super().__init__()
        self.order_calls = []
        self.fail_history = False

    def handle(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") in {"get_orders", "get_order_details", "get_delivery_status"}:
            self.order_calls.append((params["name"], params["arguments"]))
        if self.fail_history and params.get("name") == "get_orders":
            return httpx.Response(503)
        return super().handle(request)

    def classify(self, request):
        body = json.loads(request.content)["messages"][-1]["content"]
        self.intent_calls.append(body)
        if "last time" in body:
            actions = [("history", "last order")]
        elif "recent orders" in body:
            actions = [("history", "provider-order-secret")]
        elif "delivery" in body or "apples" in body:
            actions = [("tracking", None)]
        else:
            actions = [("history", None)]
            if "milk" in body:
                actions.insert(0, ("search", "milk"))
        plan = {
            "groups": [
                {
                    "dependent": False,
                    "conditions": [],
                    "actions": [{"kind": kind, "reference": reference, "quantity": None}],
                }
                for kind, reference in actions
            ],
            "question": None,
        }
        if "if eggs" in body:
            plan["groups"].append({
                "dependent": True,
                "conditions": [{"kind": "available", "reference": "eggs"}],
                "actions": [{"kind": "cart_add", "reference": "eggs", "quantity": 1}],
            })
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(plan)}}],
        })


ORDERS = OrderChat()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, ORDERS)], indirect=True)
async def test_typed_order_reads_use_current_account_and_keep_targets_private(local_app):
    chat = await connect(local_app[0], ORDERS)
    history = await chat("I need to check my order history")
    assert "recent" in history.lower() and "provider-order-secret" not in history
    assert ORDERS.order_calls == [("get_orders", {"orderType": "INSTAMART", "count": 5, "activeOnly": False})]

    # Follow-up must use the provider ID from the displayed result, never a model reference.
    details = await chat("tell me about that order")
    assert "Milk 1 L" in details and "provider-order-secret" not in details
    assert ORDERS.order_calls[-1] == ("get_order_details", {"orderId": "provider-order-secret"})

    tracking = await chat("Could you check where my delivery is?")
    assert "Packed" in tracking and "ETA" in tracking
    assert "provider-address-secret" not in tracking and "provider-order-secret" not in tracking
    assert ORDERS.order_calls[-2:] == [
        ("get_orders", {"orderType": "INSTAMART", "count": 5, "activeOnly": True}),
        ("get_delivery_status", {"orderId": "provider-order-secret", "addressId": "provider-address-secret"}),
    ]

    await chat("Use home today")
    mixed = await chat("Could you find milk and show my orders?")
    assert "Milk" in mixed and "recent" in mixed.lower()
    assert ORDERS.search_calls == [("home-id", "milk")]
    assert ORDERS.order_calls[-1][0] == "get_orders"
    assert ORDERS.intent_calls == [
        "I need to check my order history",
        "Could you check where my delivery is?",
        "Could you find milk and show my orders?",
    ]
    before = len(ORDERS.order_calls)
    assert "product or an order" in (await chat("it")).lower()
    assert len(ORDERS.order_calls) == before
    details = await chat("tell me about that order")
    assert "Milk 1 L" in details and "provider-order-secret" not in details
    assert ORDERS.order_calls[-1] == ("get_order_details", {"orderId": "provider-order-secret"})

    mixed = await chat("Could you show my orders and add eggs if eggs are available?")
    assert "recent" in mixed.lower() and "no changes were made" in mixed.lower()
    assert ORDERS.order_calls[-1] == ("get_orders", {"orderType": "INSTAMART", "count": 5, "activeOnly": False})
    assert not ORDERS.writes


REDIRECTS = OrderChat()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, REDIRECTS)], indirect=True)
async def test_typed_order_reads_cannot_redirect_to_an_unverified_order(local_app):
    chat = await connect(local_app[0], REDIRECTS)
    messages = [
        "I need to show my orders and prices last time",
        "I need to check my recent orders",
        "Could you find apples?",
        "Could you check where my delivery is for my last order?",
        "Where is my delivery for order one?",
        "Where is my delivery for my other order?",
        "I need to check my order history today",
        "Could you show my orders and only the last one?",
        "Could you show my orders and check the last one?",
        "Could you show my orders and show only my recent orders today?",
    ]
    for message in messages:
        reply = await chat(message)
        assert "provider-order-secret" not in reply
    assert REDIRECTS.intent_calls == messages
    assert not REDIRECTS.order_calls and not REDIRECTS.writes


FAILED_HISTORY = OrderChat()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, FAILED_HISTORY)], indirect=True)
async def test_failed_overview_drops_the_previous_order_reference(local_app):
    chat = await connect(local_app[0], FAILED_HISTORY)
    assert "recent" in (await chat("I need to check my order history")).lower()
    FAILED_HISTORY.fail_history = True
    assert "couldn’t verify" in await chat("I need to check my order history")
    FAILED_HISTORY.fail_history = False

    before = len(FAILED_HISTORY.order_calls)
    reply = await chat("tell me about that order")
    assert "Milk 1 L" not in reply
    assert len(FAILED_HISTORY.order_calls) == before
