"""Signed shopping replies distinguish why no request was carried out."""

import json

import pytest
import test_connect_handoff
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import connect
from test_shared_shopping import SharedShopper, action

local_app = test_connect_handoff.local_app


class CartClearShopper(SharedShopper):
    def __init__(self):
        super().__init__()
        self.clear_calls = []

    def get_cart(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "clear_cart":
            self.clear_calls.append(params["arguments"])
        return super().get_cart(request)


PRIVATE = SharedShopper()
OVERLONG = SharedShopper()
UNCLEAR = SharedShopper()
UNAVAILABLE = SharedShopper()
MISSING_PACK = SharedShopper()
CHECK_UNAVAILABLE = SharedShopper()
CLEAR = CartClearShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize(("local_app", "shopper", "request_text", "actions", "expected", "model_calls"), [
    ((exchange, PRIVATE), PRIVATE, "Send the cart to 42 Sample Road. Can you find sorghum flour?", None,
     "Leave out personal details", 0),
    ((exchange, OVERLONG), OVERLONG, "Find bread " * 23, None,
     "Try a shorter message", 0),
    ((exchange, UNCLEAR), UNCLEAR, "What about the other thing?",
     [action("unresolved", "What about the other thing?")],
     "Which part should I check first?", 1),
    ((exchange, UNAVAILABLE), UNAVAILABLE, "Could you look for lentils?", None,
     "I couldn’t check that right now", 1),
], indirect=["local_app"], ids=["private", "long", "unclear", "provider outage"])
async def test_shopping_explains_why_a_request_could_not_be_checked(
    local_app, shopper, request_text, actions, expected, model_calls,
):
    chat = await connect(local_app[0], shopper)
    shopper.actions = actions

    reply = await chat(request_text)

    assert expected in reply
    assert len(shopper.inputs) == model_calls
    assert not shopper.search_calls and not shopper.cart_calls
    assert shopper.button is None


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MISSING_PACK)], indirect=True)
async def test_missing_pack_reference_does_not_block_independent_bill_read(local_app):
    chat = await connect(local_app[0], MISSING_PACK)
    MISSING_PACK.actions = [
        action("cart_read", "Show my bill"),
        action("cart_set", "and make it three packs", reference=True, item="it", count="three", unit="packs"),
    ]

    reply = await chat("Show my bill and make it three packs")

    assert "Full total: ₹65" in reply
    assert "which pack" in reply
    assert MISSING_PACK.cart_calls == ["get_cart"]
    assert MISSING_PACK.cart_check_inputs == []
    assert MISSING_PACK.writes == []
    assert MISSING_PACK.button is None


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CHECK_UNAVAILABLE)], indirect=True)
async def test_cart_verification_outage_does_not_offer_a_change(local_app):
    chat = await connect(local_app[0], CHECK_UNAVAILABLE)
    request = "Add two packs of milk"
    CHECK_UNAVAILABLE.actions = [action("cart_add", request, item="milk", count="two", unit="packs")]

    reply = await chat(request)

    assert "I couldn’t check that right now" in reply
    assert len(CHECK_UNAVAILABLE.inputs) == len(CHECK_UNAVAILABLE.cart_check_inputs) == 1
    assert not CHECK_UNAVAILABLE.cart_calls and not CHECK_UNAVAILABLE.writes
    assert CHECK_UNAVAILABLE.button is None


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CLEAR)], indirect=True)
async def test_clear_requires_independent_agreement_and_exact_button(local_app):
    client, _ = local_app
    chat = await connect(client, CLEAR)
    await chat("Use my home today")
    request = "Please empty my entire basket."
    CLEAR.actions = [action("cart_clear", request)]
    CLEAR.cart_check = [action("unresolved", request)]

    assert "No cart changes" in await chat(request)
    assert CLEAR.button is None and not CLEAR.clear_calls and not CLEAR.writes
    CLEAR.cart_check = CLEAR.actions
    assert "confirm" in (await chat(request)).lower()
    assert CLEAR.button and not CLEAR.clear_calls and not CLEAR.writes

    button = CLEAR.button
    reply = await chat("", button)
    assert reply == "Cart updated.\n\nYour Swiggy cart is empty."
    assert CLEAR.clear_calls == [{}] and CLEAR.writes == []
    assert CLEAR.cart_calls[-2:] == ["clear_cart", "get_cart"]
    await deliver(client, PHONE, "", event=f"wamid.prose{len(CLEAR.texts) - 1}", button=button)
    await process(client)
    assert CLEAR.clear_calls == [{}] and CLEAR.writes == []
