"""Only the current Meta-accepted catalog exposure can bind a cart add."""

import pytest
import test_connect_handoff
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import connect
from test_shared_shopping import DefaultShopper, action

local_app = test_connect_handoff.local_app
SHOPPERS = {reason: DefaultShopper() for reason in ("unconfirmed", "intervening", "mixed")}


@pytest.mark.asyncio
@pytest.mark.parametrize(("stale_reason", "local_app"), [
    (reason, (exchange, shopper)) for reason, shopper in SHOPPERS.items()
], indirect=["local_app"])
async def test_unconfirmed_stale_or_mixed_catalog_reply_cannot_authorize_an_add(local_app, stale_reason):
    shopper = SHOPPERS[stale_reason]
    client, _ = local_app
    chat = await connect(client, shopper)
    await chat("Use my home today")
    search = "Look up milk"
    shopper.actions = [action("search", search, item="milk")]
    if stale_reason == "unconfirmed":
        shopper.reject_next_reply = True
        await deliver(client, PHONE, search, event="wamid.unaccepted-catalog")
        assert (await process(client))["unconfirmed"] == 1
    elif stale_reason == "intervening":
        assert "Milk" in await chat(search)
        shopper.actions = [action("cart_read", "Show my cart")]
        assert "Full total:" in await chat("Show my cart")
    else:
        search = "Look up eggs and show my cart"
        shopper.actions = [action("search", "Look up eggs", item="eggs"), action("cart_read", "and show my cart")]
        reply = await chat(search)
        assert "Egg" in reply and "Milk" in reply and "Full total:" in reply

    request = "Add one pack of that one"
    shopper.actions = [{
        "kind": "cart_add", "source": request, "reference": "catalog_item",
        "item": "that one", "unit": "pack", "count": "one",
    }]
    shopper.cart_check = shopper.actions
    reply = await chat(request)

    assert "which pack" in reply.casefold()
    assert not shopper.writes and not shopper.button
    assert shopper.inputs[-1].get("catalog_item") is None
    assert shopper.search_calls == [("home-id", "eggs" if stale_reason == "mixed" else "milk")]
