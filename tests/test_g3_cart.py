"""Direct single-pack changes through the signed WhatsApp route."""

import pytest
import test_connect_handoff
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import connect
from test_shared_shopping import DefaultShopper, action

local_app = test_connect_handoff.local_app
SHOPPER = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SHOPPER)], indirect=True)
async def test_clear_named_quantity_change_updates_once_and_returns_bill_without_tap(local_app):
    chat = await connect(local_app[0], SHOPPER)
    await chat("Use my home today")
    SHOPPER.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    request = "Make milk three packs"
    SHOPPER.actions = [action("cart_set", request, item="milk", count="three", unit="packs")]
    SHOPPER.cart_check = SHOPPER.actions

    event = f"wamid.prose{len(SHOPPER.texts)}"
    reply = await chat(request)

    assert "Full total: ₹185" in reply
    assert SHOPPER.button is None
    assert SHOPPER.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 3}],
    }]
    await deliver(local_app[0], PHONE, request, event=event)
    await process(local_app[0])
    assert len(SHOPPER.writes) == 1


PRICIER = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PRICIER)], indirect=True)
async def test_higher_shown_price_still_requires_a_tap(local_app):
    chat = await connect(local_app[0], PRICIER)
    await chat("Use my home today")
    PRICIER.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    PRICIER.existing_milk_price = 61
    request = "Make milk three packs"
    PRICIER.actions = [action("cart_set", request, item="milk", count="three", unit="packs")]
    PRICIER.cart_check = PRICIER.actions

    reply = await chat(request)
    assert "₹61 per pack" in reply and PRICIER.button and not PRICIER.writes
    assert "Full total: ₹185" in await chat("", PRICIER.button)
    assert len(PRICIER.writes) == 1


MISREAD = {
    wording: shopper for wording, shopper in (
        ("Is milk three packs?", DefaultShopper()),
        ("Add three packs of milk", DefaultShopper()),
        ("Make milk three packs tomorrow", DefaultShopper()),
    )
}


@pytest.mark.asyncio
@pytest.mark.parametrize(("request_text", "local_app"), [
    (wording, (exchange, shopper)) for wording, shopper in MISREAD.items()
], indirect=["local_app"])
async def test_matching_but_unverified_proposals_do_not_write_directly(local_app, request_text):
    shopper = MISREAD[request_text]
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.actions = [action("cart_set", request_text, item="milk", count="three", unit="packs")]
    shopper.cart_check = shopper.actions

    await chat(request_text)
    assert not shopper.writes
