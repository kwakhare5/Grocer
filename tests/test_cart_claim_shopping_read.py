"""Recover an interrupted reorder when the candidate shopping route is disabled."""

import httpx
import pytest
import test_connect_handoff
from test_cart_recovery import InterruptedWrite
from test_connect_handoff import (
    APP_SECRET,
    JOB_SECRET,
    PHONE,
    TOKEN_KEY,
    deliver,
    exchange,
    process,
)
from test_prose import RepeatCart, connect
from test_shared_shopping import SharedShopper, action

from grocer_backend.app import Settings, create_app

local_app = test_connect_handoff.local_app
SHOPPER = RepeatCart()
DISABLED_WRITES = RepeatCart()


class SharedRepeatCart(RepeatCart, SharedShopper):
    pass


SHARED_RECOVERY = SharedRepeatCart()
NO_CLAIM_SCHEMA = SharedShopper()
NO_CLAIM_SCHEMA.cart_writes_enabled = False
NO_CLAIM_RETIRED = RepeatCart()
NO_CLAIM_RETIRED.cart_writes_enabled = False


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


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, DISABLED_WRITES)], indirect=True)
async def test_cart_read_recovers_interrupted_edit_after_writes_are_disabled(local_app):
    client, pool = local_app
    chat = await connect(client, DISABLED_WRITES)
    await chat("Use home today")
    assert "500 ml" in await chat("Can you reorder my last order?")
    DISABLED_WRITES.interrupt_write = True
    assert (await deliver(client, PHONE, "", event="wamid.disabled-interrupted", button=DISABLED_WRITES.button)).status_code == 200
    with pytest.raises(InterruptedWrite):
        await process(client)
    DISABLED_WRITES.interrupt_write = False
    assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 1

    app = create_app(
        Settings(
            whatsapp_number="15550000000",
            app_secret=APP_SECRET,
            connect_secret="local-connect-signing-secret",
            job_secret=JOB_SECRET,
            verify_token="local-webhook-verification",
            swiggy_client_id="local-swiggy-client",
            token_encryption_key=TOKEN_KEY,
            whatsapp_access_token="local-meta-token",
            whatsapp_phone_number_id="123456789",
        ),
        pool,
        whatsapp_transport=DISABLED_WRITES,
        address_transport=DISABLED_WRITES.address_transport,
        token_transport=httpx.MockTransport(exchange),
        cart_writes_enabled=False,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as restarted:
        original = [item.copy() for item in DISABLED_WRITES.items]
        DISABLED_WRITES.items[0]["quantity"] = 4
        assert (await deliver(restarted, PHONE, "cart", event="wamid.disabled-mismatch")).status_code == 200
        await process(restarted)
        assert "paused cart edits" in DISABLED_WRITES.texts[-1]
        assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 1
        DISABLED_WRITES.items = original
        assert (await deliver(restarted, PHONE, "cart", event="wamid.disabled-recovery")).status_code == 200
        await process(restarted)
        assert "The cart now matches your previous edit." in DISABLED_WRITES.texts[-1]
        assert "× 2" in DISABLED_WRITES.texts[-1]
        assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
        assert (await deliver(restarted, PHONE, "make milk three", event="wamid.disabled-edit")).status_code == 200
        await process(restarted)
        assert DISABLED_WRITES.cart_calls.count("update_cart") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SHARED_RECOVERY)], indirect=True)
async def test_shared_read_recovers_claim_and_disabled_write_remains_blocked(local_app):
    client, pool = local_app
    shopper = SHARED_RECOVERY
    chat = await connect(client, shopper)
    await chat("Use home today")
    assert "500 ml" in await chat("Can you reorder my last order?")
    shopper.interrupt_write = True
    assert (await deliver(client, PHONE, "", event="wamid.shared-interrupted", button=shopper.button)).status_code == 200
    with pytest.raises(InterruptedWrite):
        await process(client)
    shopper.interrupt_write = False
    assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 1

    app = create_app(
        Settings(
            whatsapp_number="15550000000",
            app_secret=APP_SECRET,
            connect_secret="local-connect-signing-secret",
            job_secret=JOB_SECRET,
            verify_token="local-webhook-verification",
            swiggy_client_id="local-swiggy-client",
            token_encryption_key=TOKEN_KEY,
            whatsapp_access_token="local-meta-token",
            whatsapp_phone_number_id="123456789",
            groq_api_key="local-groq-key",
        ),
        pool,
        whatsapp_transport=httpx.MockTransport(shopper.handle_async_request),
        address_transport=shopper.address_transport,
        groq_transport=shopper.intent_transport,
        token_transport=httpx.MockTransport(exchange),
        shared_shopping_enabled=True,
        cart_writes_enabled=False,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as restarted:
        shopper.actions = [action("cart_read", "Show my cart")]
        assert (await deliver(restarted, PHONE, "Show my cart", event="wamid.shared-recovery")).status_code == 200
        await process(restarted)
        assert "The cart now matches your previous edit." in shopper.texts[-1]
        assert "Milk (500 ml) × 2" in shopper.texts[-1]
        assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
        shopper.actions = [
            action("cart_add", "Add two packs of milk", item="milk", unit="packs", count="two"),
            action("cart_read", "and show my bill"),
        ]
        shopper.cart_check = shopper.actions
        assert (await deliver(restarted, PHONE, "Add two packs of milk and show my bill",
                              event="wamid.shared-disabled-edit")).status_code == 200
        await process(restarted)
        assert "To change it, open Swiggy" in shopper.texts[-1]
        assert "Full total: ₹185" in shopper.texts[-1]
        assert shopper.cart_calls.count("update_cart") == 1
        assert len(shopper.writes) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, NO_CLAIM_SCHEMA)], indirect=True)
async def test_shared_cart_read_works_without_cart_claim_table(local_app):
    client, pool = local_app
    assert not await pool.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL")
    chat = await connect(client, NO_CLAIM_SCHEMA)
    NO_CLAIM_SCHEMA.actions = [action("cart_read", "Show my cart")]
    reply = await chat("Show my cart")
    assert "Full total: ₹65" in reply
    assert NO_CLAIM_SCHEMA.cart_calls == ["get_cart"]
    assert not NO_CLAIM_SCHEMA.writes


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, NO_CLAIM_RETIRED)], indirect=True)
async def test_retired_cart_route_works_without_cart_claim_table(local_app):
    client, pool = local_app
    assert not await pool.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL")
    chat = await connect(client, NO_CLAIM_RETIRED)
    assert "Shopping requests aren’t available" in await chat("cart")
    assert NO_CLAIM_RETIRED.cart_calls == []
