"""Recover an interrupted reorder when the candidate shopping route is disabled."""

import pytest
import test_connect_handoff
from test_cart_recovery import InterruptedWrite
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import RepeatCart, connect

local_app = test_connect_handoff.local_app
SHOPPER = RepeatCart()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SHOPPER)], indirect=True)
async def test_show_my_cart_reconciles_interrupted_reorder_without_replaying_it(local_app):
    client, pool = local_app
    chat = await connect(client, SHOPPER)
    await chat("Use home today")

    preview = await chat("Can you reorder my last order?")
    assert "500 ml" in preview and SHOPPER.button
    assert "update_cart" not in SHOPPER.cart_calls

    SHOPPER.interrupt_write = True
    receipt = await deliver(client, PHONE, "", event="wamid.interrupted-reorder", button=SHOPPER.button)
    assert receipt.status_code == 200
    with pytest.raises(InterruptedWrite):
        await process(client)
    assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 1

    SHOPPER.interrupt_write = False
    reply = await chat("Show my cart")

    assert "The cart now matches your previous edit." in reply
    assert "Milk (500 ml) × 2" in reply and "Full total: ₹185" in reply
    assert SHOPPER.cart_calls.count("update_cart") == 1
    assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
