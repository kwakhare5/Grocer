"""Recover an approved checkout through the scheduled worker on disposable PostgreSQL."""

import asyncio
from contextlib import asynccontextmanager
from os import environ

import asyncpg
import httpx
import pytest
import pytest_asyncio
import test_checkout_flow
from cryptography.fernet import Fernet
from test_checkout_approval import SECRET, SHOPPER
from test_checkout_flow import Provider, address_lookup, force_due

from grocer_backend.checkout_flow import (
    CheckoutClaim,
    CheckoutFlow,
    IssuedCheckoutPrompt,
)
from grocer_backend.checkout_provider import SwiggyCheckout
from grocer_backend.checkout_recovery import CheckoutRecovery

GENERATION = "synthetic-scheduled-generation"
RECIPIENT = b"synthetic-whatsapp-recipient"

db = test_checkout_flow.db


@pytest_asyncio.fixture
async def pool(db):
    schema = await db.fetchval("SELECT current_schema()")
    async with asyncpg.create_pool(
        environ["GROCER_CONNECT_TEST_DSN"], min_size=1, max_size=4, server_settings={"search_path": schema},
    ) as result:
        yield result


async def start_attempt(db, flow, provider, key, *, send=True):
    prompt = await flow.prepare(db, SHOPPER, GENERATION, provider, address_lookup, choice="Google Pay")
    assert isinstance(prompt, IssuedCheckoutPrompt)
    async with db.transaction():
        claim = await flow.claim_tap(
            db, SHOPPER, GENERATION, provider, address_lookup, f"checkout:{prompt.button_id}",
        )
        assert isinstance(claim, CheckoutClaim)
        await flow.bind_recipient(db, claim, key.encrypt(RECIPIENT))
    if send:
        assert "payment is pending" in await flow.send(db, provider, claim)
    await force_due(db)
    return claim


@pytest.mark.asyncio
async def test_concurrent_scheduled_wakes_record_one_receipt_and_one_reply(db, pool):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    claim = await start_attempt(db, flow, provider, key)

    @asynccontextmanager
    async def open_provider(_db, sender):
        assert sender == SHOPPER
        yield GENERATION, provider

    restarted = CheckoutFlow(SECRET, key, execution_enabled=True)
    recovery = CheckoutRecovery(pool, restarted, key)
    assert await recovery.process_due(open_provider, allowed_sender_hash=b"t" * 32) is None
    assert await restarted.blocks_cart(db, SHOPPER)

    await asyncio.gather(recovery.process_due(open_provider), recovery.process_due(open_provider))
    assert not await restarted.blocks_cart(db, SHOPPER)
    assert await restarted.confirmed_order_ids(db, SHOPPER, GENERATION, attempt_id=claim.attempt_id) == ("order-synthetic",)

    [reply] = await db.fetch("SELECT encrypted_recipient, encrypted_body FROM connect_outbound")
    assert key.decrypt(reply["encrypted_recipient"]) == RECIPIENT
    assert b"Swiggy confirmed your Instamart order" in key.decrypt(reply["encrypted_body"])
    assert raw.start_calls == 1
    assert raw.confirm_calls == 0


@pytest.mark.asyncio
async def test_crash_between_claim_and_send_stays_blocked_without_starting_an_order(db, pool):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    await start_attempt(db, flow, provider, key, send=False)

    @asynccontextmanager
    async def open_provider(_db, _sender):
        yield GENERATION, provider

    recovery = CheckoutRecovery(pool, flow, key)
    await recovery.process_due(open_provider)
    await recovery.process_due(open_provider)
    assert raw.start_calls == 0
    assert await flow.blocks_cart(db, SHOPPER)
    [body] = await db.fetch("SELECT encrypted_body FROM connect_outbound")
    assert b"Swiggy support" in key.decrypt(body["encrypted_body"])


@pytest.mark.asyncio
async def test_scheduler_continues_silent_settlement_after_contact_data_is_removed(db, pool):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    await start_attempt(db, flow, provider, key)
    await db.execute("UPDATE shopping_checkout_attempt SET encrypted_recipient = NULL")

    @asynccontextmanager
    async def open_provider(_db, _sender):
        yield GENERATION, provider

    await CheckoutRecovery(pool, flow, key).process_due(open_provider)
    assert not await flow.blocks_cart(db, SHOPPER)
    assert await flow.confirmed_order_ids(db, SHOPPER, GENERATION) == ("order-synthetic",)
    assert await db.fetchval("SELECT count(*) FROM connect_outbound") == 0



@pytest.mark.asyncio
async def test_scheduled_confirmation_and_notice_rollback_together(db, pool):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    claim = await start_attempt(db, flow, provider, key)

    @asynccontextmanager
    async def open_provider(_db, _sender):
        yield GENERATION, provider

    registered = []

    async def stop_before_commit(connection, generation, notice):
        assert notice.address_id == "delivery-address"
        assert notice.attempt_id == claim.attempt_id
        ids = await flow.confirmed_order_ids(connection, SHOPPER, generation, attempt_id=claim.attempt_id)
        assert ids == notice.order_ids
        raise RuntimeError("simulated process interruption")

    recovery = CheckoutRecovery(pool, flow, key)
    with pytest.raises(RuntimeError, match="simulated process interruption"):
        await recovery.process_due(open_provider, on_confirmed=stop_before_commit)
    assert await flow.blocks_cart(db, SHOPPER)
    assert await flow.confirmed_order_ids(db, SHOPPER, GENERATION) == ()
    assert await db.fetchval("SELECT count(*) FROM connect_outbound") == 0

    async def register_order(connection, generation, notice):
        registered.extend(await flow.confirmed_order_ids(
            connection, SHOPPER, generation, attempt_id=notice.attempt_id,
        ))

    await force_due(db)
    await recovery.process_due(open_provider, on_confirmed=register_order)
    assert registered == ["order-synthetic"]
    assert not await flow.blocks_cart(db, SHOPPER)
    assert await db.fetchval("SELECT count(*) FROM connect_outbound") == 1
    assert raw.start_calls == 1


@pytest.mark.asyncio
async def test_reconnected_account_cannot_check_earlier_payment_or_receive_its_notice(db, pool):
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    await start_attempt(db, flow, SwiggyCheckout(Provider()), key)

    async def unexpected_provider_call(name, args):
        raise AssertionError(f"Unexpected Swiggy call {name}")

    @asynccontextmanager
    async def open_provider(_db, _sender):
        yield "new connection generation", SwiggyCheckout(unexpected_provider_call)

    await CheckoutRecovery(pool, flow, key).process_due(open_provider)
    assert await flow.blocks_cart(db, SHOPPER)
    assert await flow.due_shoppers(db) == []
    assert await db.fetchval("SELECT count(*) FROM connect_outbound") == 0
    assert await db.fetchval("SELECT encrypted_recipient FROM shopping_checkout_attempt") is None


@pytest.mark.asyncio
async def test_provider_rate_limit_defers_recovery_without_releasing_cart(db, pool):
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    await start_attempt(db, flow, SwiggyCheckout(Provider()), key)
    request = httpx.Request("POST", "https://example.invalid/oauth")
    response = httpx.Response(429, headers={"Retry-After": "1200"}, request=request)
    openings = 0

    @asynccontextmanager
    async def open_provider(_db, _sender):
        nonlocal openings
        openings += 1
        response.raise_for_status()
        yield None

    recovery = CheckoutRecovery(pool, flow, key)
    await recovery.process_due(open_provider)
    await recovery.process_due(open_provider)
    assert openings == 1
    assert await flow.blocks_cart(db, SHOPPER)
    assert await db.fetchval("SELECT next_check_at > now() + interval '19 minutes' FROM shopping_checkout_attempt")
    assert await db.fetchval("SELECT count(*) FROM connect_outbound") == 0
