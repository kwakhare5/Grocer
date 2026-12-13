from datetime import timedelta
from os import environ
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet
from test_checkout_approval import SECRET, SHOPPER, review

from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.checkout_flow import (
    CheckoutClaim,
    CheckoutFlow,
    IssuedCheckoutPrompt,
)
from grocer_backend.checkout_provider import SwiggyCheckout


@pytest_asyncio.fixture
async def db():
    dsn = environ["GROCER_CONNECT_TEST_DSN"]
    uri = urlsplit(dsn)
    assert uri.hostname == "127.0.0.1" and uri.path == "/grocer_connect_test"
    schema = f"checkout_{uuid4().hex}"
    connection = await asyncpg.connect(dsn)
    await connection.execute(f"CREATE SCHEMA {schema}")
    try:
        await connection.execute(f"SET search_path TO {schema}")
        for file in ("local-connect.sql", "local-checkout.sql"):
            await connection.execute(Path("db", file).read_text(encoding="utf-8"))
        await connection.execute(
            "INSERT INTO swiggy_connections VALUES ($1, $2, now())", SHOPPER, b"test",
        )
        yield connection
    finally:
        await connection.execute(f"DROP SCHEMA {schema} CASCADE")
        await connection.close()


class Provider:
    def __init__(self):
        self.cart = review().cart.model_dump(by_alias=True, mode="json")
        self.start_calls = 0
        self.confirm_calls = 0
        self.timeout = False
        self.options = {
            "placeOrderToolName": "checkout",
            "allMethods": [
                {"id": "gpay://upi/", "displayName": "Google Pay", "kind": "intent"},
                {"id": "qr", "kind": "qr"},
            ],
        }
        self.start_result = {
            "orderId": "order-synthetic",
            "paasId": "transaction-synthetic",
            "bridgeUrl": "https://mcp.swiggy.com/synthetic-payment",
            "isQrFlow": False,
            "pollingIntervalInMs": 25000,
            "maxTimeToPollForInMs": 600000,
            "paymentMethod": "UPI",
            "status": "PENDING_PAYMENT",
        }
        self.payment = {
            "orderId": "order-synthetic",
            "paasId": "transaction-synthetic",
            "status": "success",
            "terminal": True,
            "isTerminalSuccess": True,
            "isTerminalFailure": False,
            "confirmed": True,
        }
        self.orders = {"orders": [], "hasMore": False}

    async def __call__(self, name, args):
        if name == "get_cart":
            return self.cart
        if name == "get_payment_options":
            assert args == {}
            return self.options
        if name == "checkout":
            assert args == {"addressId": "delivery-address", "paymentMethod": "UPI", "intentApp": "gpay://upi/"}
            self.start_calls += 1
            if self.timeout:
                raise httpx.ReadTimeout("scripted timeout")
            return self.start_result
        if name == "check_payment_status":
            assert args == {"orderId": "order-synthetic", "paasId": "transaction-synthetic"}
            return self.payment
        if name == "confirm_order":
            assert args == {"orderId": "order-synthetic", "paasId": "transaction-synthetic"}
            self.confirm_calls += 1
            return {"orderId": "order-synthetic", "result": "success"}
        if name == "get_orders":
            return self.orders
        raise AssertionError(name)


async def address_lookup(address_id):
    assert address_id == "delivery-address"
    return "Test delivery line"


@pytest.mark.asyncio
async def test_verified_tap_starts_one_attempt_and_recovers_pending_payment(db):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)

    options = await flow.prepare(db, SHOPPER, "generation", provider, address_lookup)
    assert isinstance(options, str) and "Google Pay" in options and "UPI QR" in options
    prompt = await flow.prepare(db, SHOPPER, "generation", provider, address_lookup, choice="Google Pay")
    assert isinstance(prompt, IssuedCheckoutPrompt)
    assert "Test delivery line" in prompt.text and "Google Pay" in prompt.text
    assert "Full total" in prompt.text and "1000" in prompt.text.replace(",", "")
    button = f"checkout:{prompt.button_id}"
    assert isinstance(await flow.claim_tap(db, SHOPPER, "generation", provider, address_lookup, "yes"), str)
    async with db.transaction():
        claim = await flow.claim_tap(db, SHOPPER, "generation", provider, address_lookup, button)
        assert isinstance(claim, CheckoutClaim)
        assert raw.start_calls == 0

    assert "https://mcp.swiggy.com/synthetic-payment" in await flow.send(db, provider, claim)
    assert raw.start_calls == 1
    async with db.transaction():
        assert isinstance(await flow.claim_tap(db, SHOPPER, "generation", provider, address_lookup, button), str)
    assert await flow.blocks_cart(db, SHOPPER)
    assert await flow.reconcile(db, SHOPPER, "generation", provider) is None  # cadence
    await db.execute(
        "UPDATE shopping_checkout_attempt SET next_check_at = now() - $1::interval", timedelta(seconds=1),
    )
    recovered = CheckoutFlow(SECRET, key, execution_enabled=True)
    assert "confirmed" in (await recovered.reconcile(db, SHOPPER, "generation", provider)).lower()
    assert not await recovered.blocks_cart(db, SHOPPER)
    assert await recovered.confirmed_order_ids(db, SHOPPER, "generation") == ("order-synthetic",)
    with pytest.raises(CheckoutUnavailable):
        await recovered.confirmed_order_ids(db, SHOPPER, "new connection")
    assert raw.confirm_calls == 0


async def approved_claim(db, flow, provider, *, generation="generation"):
    prompt = await flow.prepare(db, SHOPPER, generation, provider, address_lookup, choice="Google Pay")
    assert isinstance(prompt, IssuedCheckoutPrompt)
    async with db.transaction():
        claim = await flow.claim_tap(
            db, SHOPPER, generation, provider, address_lookup, f"checkout:{prompt.button_id}",
        )
    assert isinstance(claim, CheckoutClaim)
    return claim


async def force_due(db):
    await db.execute("UPDATE shopping_checkout_attempt SET next_check_at = now() - interval '1 second'")


@pytest.mark.asyncio
async def test_ambiguous_checkout_timeout_survives_restart_and_does_not_send_again(db):
    raw = Provider()
    raw.timeout = True
    provider = SwiggyCheckout(raw)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    assert "paused" in await flow.send(db, provider, claim)
    assert raw.start_calls == 1

    restarted = CheckoutFlow(SECRET, key, execution_enabled=True)
    assert "paused" in await restarted.send(db, provider, claim)
    await force_due(db)
    assert SHOPPER in await restarted.due_shoppers(db)
    assert "support" in await restarted.reconcile(db, SHOPPER, "generation", provider)
    assert await restarted.blocks_cart(db, SHOPPER)
    assert "paused" in await restarted.prepare(db, SHOPPER, "generation", provider, address_lookup)
    assert raw.start_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["quantity", "fee", "address", "connection", "removed_option", "new_choice"])
async def test_changed_checkout_requires_fresh_approval(db, change):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    prompt = await flow.prepare(db, SHOPPER, "generation", provider, address_lookup, choice="Google Pay")
    assert isinstance(prompt, IssuedCheckoutPrompt)
    generation, lookup = "generation", address_lookup
    if change == "quantity":
        raw.cart["items"][0]["quantity"] += 1
    elif change == "fee":
        raw.cart["billBreakdown"]["lineItems"][0]["value"] = "996"
        raw.cart["billBreakdown"]["lineItems"][1]["value"] = "4"
    elif change == "address":
        async def lookup(address_id):
            return "Changed delivery line"
    elif change == "connection":
        generation = "new connection"
    elif change == "removed_option":
        raw.options["allMethods"][0]["enabled"] = False
    elif change == "new_choice":
        assert isinstance(
            await flow.prepare(db, SHOPPER, generation, provider, lookup, choice="UPI QR"), IssuedCheckoutPrompt,
        )

    async with db.transaction():
        reply = await flow.claim_tap(db, SHOPPER, generation, provider, lookup, f"checkout:{prompt.button_id}")
    assert isinstance(reply, str) and "changed" in reply
    assert not await flow.blocks_cart(db, SHOPPER)
    assert raw.start_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("cart_changed", [False, True])
async def test_terminal_payment_failure_unlocks_only_with_matching_cart_and_history(db, cart_changed):
    raw = Provider()
    raw.payment.update(status="failed", isTerminalSuccess=False, isTerminalFailure=True, confirmed=False)
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    await flow.send(db, provider, claim)
    if cart_changed:
        raw.cart["items"][0]["quantity"] += 1
    await force_due(db)
    assert await flow.reconcile(db, SHOPPER, "generation", provider)
    assert await flow.blocks_cart(db, SHOPPER) is cart_changed
    assert raw.confirm_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatched_result", [False, True])
async def test_confirm_requires_exact_approved_provider_result_and_terminal_success(db, mismatched_result):
    raw = Provider()
    raw.payment["confirmed"] = False
    if mismatched_result:
        raw.start_result["cartTotal"] = 1000.01
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    reply = await flow.send(db, provider, claim)
    assert ("https://" in reply) is not mismatched_result
    await force_due(db)
    assert await flow.reconcile(db, SHOPPER, "generation", provider)
    assert raw.confirm_calls == int(not mismatched_result)
    assert await flow.blocks_cart(db, SHOPPER) is mismatched_result


@pytest.mark.asyncio
@pytest.mark.parametrize("split_kind", ["partial", "ambiguous_pending"])
async def test_split_result_never_retries_or_treats_one_payment_as_covering_every_store(db, split_kind):
    raw = Provider()
    second_item = {**raw.cart["items"][0], "spinId": "other-spin", "skuId": "other-sku", "storeId": "store-b"}
    raw.cart["items"].append(second_item)
    if split_kind == "partial":
        raw.start_result = {
            "orders": [
                {"orderId": "order-synthetic", "status": "PLACED"},
                {"status": "FAILED", "error": "Unavailable"},
            ],
            "orderCount": 2,
            "successCount": 1,
            "failureCount": 1,
            "allSucceeded": False,
            "paymentMethod": "UPI",
        }
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    reply = await flow.send(db, provider, claim)
    assert "https://" not in reply
    if split_kind == "partial":
        assert "Store result 1 · confirmed" in reply
        assert "Store result 2 · failed" in reply
        assert await flow.confirmed_order_ids(db, SHOPPER, "generation") == ("order-synthetic",)
    await force_due(db)
    assert await flow.reconcile(db, SHOPPER, "generation", provider)
    assert await flow.blocks_cart(db, SHOPPER)


@pytest.mark.asyncio
async def test_default_checkout_lock_never_qualifies_or_contacts_provider(db):
    async def denied_call(name, args):
        raise AssertionError(name)

    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()))
    provider = SwiggyCheckout(denied_call)
    assert "locked" in await flow.prepare(db, SHOPPER, "generation", provider, address_lookup, choice="Google Pay")
    assert "locked" in await flow.claim_tap(db, SHOPPER, "generation", provider, address_lookup, "checkout:" + "a" * 32)
    assert await flow.reconcile(db, SHOPPER, "generation", provider) is None


@pytest.mark.asyncio
async def test_revoking_approval_prevents_tap_even_if_cart_is_the_same(db):
    raw = Provider()
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    prompt = await flow.prepare(db, SHOPPER, "generation", provider, address_lookup, choice="Google Pay")
    assert isinstance(prompt, IssuedCheckoutPrompt)
    await flow.revoke(db, SHOPPER)
    async with db.transaction():
        reply = await flow.claim_tap(
            db, SHOPPER, "generation", provider, address_lookup, f"checkout:{prompt.button_id}",
        )
    assert isinstance(reply, str) and "expired" in reply
    assert not await flow.blocks_cart(db, SHOPPER)
    assert raw.start_calls == 0


class InterruptedConfirmation(BaseException):
    """Simulate the process stopping after Swiggy receives confirm_order."""


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [httpx.ReadTimeout("confirm timeout"), InterruptedConfirmation()])
async def test_order_confirmation_claim_survives_interruptions_without_resending(db, failure):
    raw = Provider()
    raw.payment["confirmed"] = False

    async def call(name, args):
        if name == "confirm_order":
            raw.confirm_calls += 1
            raise failure
        return await raw(name, args)

    provider = SwiggyCheckout(call)
    key = Fernet(Fernet.generate_key())
    flow = CheckoutFlow(SECRET, key, execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    await flow.send(db, provider, claim)
    await force_due(db)
    if isinstance(failure, InterruptedConfirmation):
        with pytest.raises(InterruptedConfirmation):
            await flow.reconcile(db, SHOPPER, "generation", provider)
    else:
        assert await flow.reconcile(db, SHOPPER, "generation", provider)

    restarted = CheckoutFlow(SECRET, key, execution_enabled=True)
    await force_due(db)
    assert await restarted.reconcile(db, SHOPPER, "generation", provider)
    assert await restarted.blocks_cart(db, SHOPPER)
    assert raw.confirm_calls == 1
    raw.payment["confirmed"] = True
    await force_due(db)
    assert await restarted.reconcile(db, SHOPPER, "generation", provider)
    assert await restarted.confirmed_order_ids(db, SHOPPER, "generation") == ("order-synthetic",)
    assert raw.confirm_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("mismatch", [{"addressId": "other-address"}, {"cartTotal": 1000.01}, {"isQrFlow": True}])
async def test_incompatible_checkout_cannot_become_a_confirmed_receipt(db, mismatch):
    raw = Provider()
    raw.start_result.update(mismatch)
    if "addressId" in mismatch:
        raw.payment.update(addressId=mismatch["addressId"])
    provider = SwiggyCheckout(raw)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    assert "https://" not in await flow.send(db, provider, claim)
    await force_due(db)
    assert "couldn’t confirm" in await flow.reconcile(db, SHOPPER, "generation", provider)
    assert await flow.blocks_cart(db, SHOPPER)
    assert await flow.confirmed_order_ids(db, SHOPPER, "generation") == ()
    assert raw.confirm_calls == 0


@pytest.mark.asyncio
async def test_expired_exact_attempt_recovers_read_only_with_minimal_reference_and_retains_deletion_ids(db):
    raw = Provider()
    requested = []

    async def call(name, args):
        requested.append(name)
        if name == "get_order_details":
            assert args == {"orderId": "order-synthetic"}
            return {
                "orderId": "order-synthetic", "status": "DELIVERED", "totalBill": 1000.0,
                "hasRefunds": False, "items": [], "bill": {"lineItems": [], "grandTotal": "1000"},
            }
        return await raw(name, args)

    provider = SwiggyCheckout(call)
    key = Fernet(Fernet.generate_key())
    await db.execute("CREATE TABLE synthetic_deferred_deletion (encrypted_ids bytea)")

    async def retain(connection, sender_hash, encryption, ids):
        assert sender_hash == SHOPPER and encryption is key and connection.is_in_transaction()
        await connection.execute("INSERT INTO synthetic_deferred_deletion VALUES ($1)", key.encrypt(ids[0].encode()))

    flow = CheckoutFlow(SECRET, key, execution_enabled=True, retain_confirmed=retain)
    claim = await approved_claim(db, flow, provider)
    await flow.send(db, provider, claim)
    await db.execute("UPDATE shopping_checkout_attempt SET expires_at=now() - interval '1 second'")
    await flow.expire(db)
    assert await db.fetchval("SELECT encrypted_payment IS NULL FROM shopping_checkout_attempt")
    requested.clear()
    await force_due(db)
    assert await flow.reconcile(db, SHOPPER, "generation", provider)
    assert requested == ["get_order_details"]
    assert key.decrypt(await db.fetchval("SELECT encrypted_ids FROM synthetic_deferred_deletion")) == b"order-synthetic"
    assert await flow.confirmed_order_ids(db, SHOPPER, "generation") == ("order-synthetic",)
    assert not await flow.blocks_cart(db, SHOPPER)


@pytest.mark.asyncio
async def test_mismatched_payment_status_cannot_confirm_or_revive_a_receipt(db):
    raw = Provider()
    raw.payment.update(addressId="unapproved-address", cartTotal=1000.01)
    added = []

    async def call(name, args):
        if name == "get_order_details":
            added.append(name)
            raise AssertionError("Contradictory binding may not be recovered as an approved order")
        return await raw(name, args)

    provider = SwiggyCheckout(call)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    await flow.send(db, provider, claim)
    await force_due(db)
    assert "couldn’t confirm" in await flow.reconcile(db, SHOPPER, "generation", provider)
    assert await db.fetchval("SELECT encrypted_recovery_order IS NULL FROM shopping_checkout_attempt")
    await db.execute("UPDATE shopping_checkout_attempt SET expires_at=now() - interval '1 second'")
    await flow.expire(db)
    assert await flow.due_shoppers(db) == []
    assert not added
    assert await flow.confirmed_order_ids(db, SHOPPER, "generation") == ()


@pytest.mark.asyncio
async def test_payment_status_regression_after_confirmation_claim_keeps_cart_blocked(db):
    raw = Provider()
    raw.payment.update(confirmed=False)

    async def call(name, args):
        if name == "confirm_order":
            raise httpx.ReadTimeout("Swiggy might have confirmed the order")
        return await raw(name, args)

    provider = SwiggyCheckout(call)
    flow = CheckoutFlow(SECRET, Fernet(Fernet.generate_key()), execution_enabled=True)
    claim = await approved_claim(db, flow, provider)
    await flow.send(db, provider, claim)
    await force_due(db)
    assert "couldn’t confirm" in await flow.reconcile(db, SHOPPER, "generation", provider)
    raw.payment.update(status="failed", isTerminalSuccess=False, isTerminalFailure=True)
    await force_due(db)
    assert "couldn’t confirm" in await flow.reconcile(db, SHOPPER, "generation", provider)
    assert await flow.blocks_cart(db, SHOPPER)
