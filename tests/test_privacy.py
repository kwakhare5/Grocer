"""Exercise privacy decisions against a disposable PostgreSQL schema."""

import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet

from grocer_backend.whatsapp_delivery import AddressPrompt

SENDER = b"shopper"
ENCRYPTION = Fernet(Fernet.generate_key())


@pytest_asyncio.fixture
async def privacy_db():
    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    target = urlsplit(dsn)
    assert target.hostname == "127.0.0.1" and target.path == "/grocer_connect_test"
    connection = await asyncpg.connect(dsn)
    schema = f"test_{uuid4().hex}"
    try:
        await connection.execute(f"CREATE SCHEMA {schema}")
        await connection.execute(f"SET search_path TO {schema}")
        for name in ("connect", "shopping", "cart-claims", "address-claims", "privacy"):
            await connection.execute(Path(f"db/local-{name}.sql").read_text(encoding="utf-8"))
        await connection.execute(
            """
            INSERT INTO swiggy_connections (sender_hash, encrypted_tokens, access_expires_at)
            VALUES ($1, $2, now() + interval '1 hour')
            """, SENDER, ENCRYPTION.encrypt(b"local tokens"),
        )
        yield connection
    finally:
        await connection.execute(f"DROP SCHEMA {schema} CASCADE")
        await connection.close()


@pytest.mark.asyncio
async def test_history_suggestions_require_a_fresh_explicit_opt_in(privacy_db):
    from grocer_backend.privacy import personalization_allowed, privacy_reply

    async def reply(message, button=None):
        async with privacy_db.transaction():
            return await privacy_reply(privacy_db, SENDER, message, button, ENCRYPTION)

    assert not await personalization_allowed(privacy_db, SENDER)
    ask = await reply("Can you suggest groceries from my past orders?")
    assert isinstance(ask, AddressPrompt)
    assert "past orders" in ask.text
    assert not await personalization_allowed(privacy_db, SENDER)
    assert await reply("yes") is None
    assert not await personalization_allowed(privacy_db, SENDER)
    await reply("", ask.code)
    assert await personalization_allowed(privacy_db, SENDER)

    await reply("Turn off personalized suggestions")
    assert not await personalization_allowed(privacy_db, SENDER)
    await reply("", ask.code)
    assert not await personalization_allowed(privacy_db, SENDER)
    assert isinstance(await reply("Can you suggest groceries from my past orders?"), str)


@pytest.mark.asyncio
async def test_explicit_preferences_can_be_read_changed_and_forgotten(privacy_db):
    from grocer_backend.privacy import (
        notifications_enabled,
        personalization_allowed,
        privacy_reply,
    )

    async def reply(message):
        async with privacy_db.transaction():
            return await privacy_reply(privacy_db, SENDER, message, None, ENCRYPTION)

    assert "don’t have" in await reply("Show my saved preferences")
    assert await reply("I prefer organic milk") is None
    assert "remember" in await reply("Please remember that I prefer organic milk")
    assert "personal details" in await reply("Remember that I prefer milk at 10 Example Street")
    assert "changed" in await reply("Change my preference from organic milk to toned milk")
    current = await reply("What preferences have you saved?")
    assert "toned milk" in current and "organic milk" not in current and "Street" not in current
    assert not await personalization_allowed(privacy_db, SENDER)

    assert await notifications_enabled(privacy_db, SENDER)
    assert "off" in await reply("Stop sending me delivery updates")
    assert not await notifications_enabled(privacy_db, SENDER)
    assert "on" in await reply("Send me delivery notifications again")
    assert await notifications_enabled(privacy_db, SENDER)
    assert "removed" in await reply("Forget that I prefer toned milk")
    assert "don’t have" in await reply("What preferences have you saved?")


@pytest.mark.asyncio
@pytest.mark.parametrize("active_order", [False, True])
async def test_approved_deletion_clears_saved_content_and_disconnects_when_safe(privacy_db, active_order):
    from grocer_backend.privacy import (
        deletion_pending,
        notifications_enabled,
        privacy_reply,
        purge_resolved_deletion,
    )
    from grocer_backend.whatsapp_delivery import queue_reply

    recipient = ENCRYPTION.encrypt(b"synthetic sender")

    async def reply(message, button=None):
        async with privacy_db.transaction():
            return await privacy_reply(
                privacy_db, SENDER, message, button, ENCRYPTION, recipient=recipient, active_order=active_order,
            )

    await privacy_db.execute(
        "INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message) VALUES ('local', $1, $2)",
        SENDER, ENCRYPTION.encrypt(b"sample chat"),
    )
    await privacy_db.execute(
        "INSERT INTO shopping_state (sender_hash, encrypted_default_address) VALUES ($1, $2)",
        SENDER, ENCRYPTION.encrypt(b"sample address reference"),
    )
    await privacy_db.execute("INSERT INTO shopping_cart_claim (sender_hash) VALUES ($1)", SENDER)
    await privacy_db.execute("INSERT INTO shopping_address_claim (sender_hash) VALUES ($1)", SENDER)
    await privacy_db.execute(
        "INSERT INTO connect_inbox (event_id, sender_hash, code_hash) VALUES ('initial connect', $1, 'code')",
        SENDER,
    )
    await privacy_db.execute(
        "INSERT INTO connect_challenges (code_hash, sender_hash) VALUES ('code', $1)", SENDER,
    )
    await privacy_db.execute(
        "INSERT INTO swiggy_oauth_requests (sender_hash, state_hash) VALUES ($1, 'state')", SENDER,
    )
    await queue_reply(privacy_db, ENCRYPTION.encrypt(b"synthetic sender"), "An earlier reply", ENCRYPTION)
    await queue_reply(privacy_db, ENCRYPTION.encrypt(b"unrelated sender"), "Unrelated reply", ENCRYPTION)
    await reply("Remember that I prefer organic milk")

    assert await reply("Delete my work address") is None
    ask = await reply("Please delete what you’ve saved about me.")
    assert isinstance(ask, AddressPrompt)
    assert "Records held by Swiggy are separate" in ask.text
    assert await reply("yes") is None
    assert "organic milk" in await reply("Show my saved preferences")
    assert await privacy_db.fetchval("SELECT count(*) FROM shopping_inbox") == 1

    response = await reply("", ask.code)
    assert "Records held by Swiggy are separate" in response
    for table in (
        "shopping_state", "shopping_inbox", "shopper_preferences", "shopper_consent",
        "shopping_cart_claim", "shopping_address_claim", "connect_inbox",
        "connect_challenges", "swiggy_oauth_requests",
    ):
        assert await privacy_db.fetchval(f"SELECT count(*) FROM {table}") == 0
    remaining = await privacy_db.fetchval("SELECT encrypted_body FROM connect_outbound")
    assert ENCRYPTION.decrypt(remaining) == b"Unrelated reply"

    if active_order:
        assert "resolve your payment or delivery" in response
        assert await deletion_pending(privacy_db, SENDER)
        assert not await notifications_enabled(privacy_db, SENDER)
        assert "resolve your payment or delivery" in await reply("Remember that I prefer new milk")
        assert await privacy_db.fetchval("SELECT count(*) FROM swiggy_connections") == 1
        async with privacy_db.transaction():
            assert await purge_resolved_deletion(privacy_db, SENDER)
    else:
        assert "disconnected Swiggy" in response
    assert not await deletion_pending(privacy_db, SENDER)
    assert await privacy_db.fetchval("SELECT count(*) FROM swiggy_connections") == 0
    assert not await purge_resolved_deletion(privacy_db, SENDER)


@pytest.mark.asyncio
async def test_expired_or_reconnected_deletion_needs_fresh_consent(privacy_db):
    from grocer_backend.privacy import expire_privacy_consents, privacy_reply

    recipient = ENCRYPTION.encrypt(b"synthetic sender")

    async def reply(message, button=None):
        async with privacy_db.transaction():
            return await privacy_reply(privacy_db, SENDER, message, button, ENCRYPTION, recipient=recipient)

    ask = await reply("Disconnect my Swiggy account")
    await privacy_db.execute(
        "UPDATE swiggy_connections SET encrypted_tokens = $1 WHERE sender_hash = $2",
        ENCRYPTION.encrypt(b"new Swiggy account"), SENDER,
    )
    assert await reply("", ask.code) is None
    ask = await reply("Delete my data")
    await privacy_db.execute("UPDATE shopper_consent SET expires_at = clock_timestamp() - interval '1 second'")
    await expire_privacy_consents(privacy_db)
    assert await reply("", ask.code) is None
    assert await privacy_db.fetchval("SELECT count(*) FROM shopper_consent") == 0
    assert await privacy_db.fetchval("SELECT count(*) FROM swiggy_connections") == 1


@pytest.mark.asyncio
async def test_unresolved_checkout_survives_deletion_until_payment_resolves(privacy_db):
    from grocer_backend.privacy import (
        deletion_pending,
        privacy_reply,
        purge_resolved_deletion,
    )

    await privacy_db.execute(Path("db/local-checkout.sql").read_text(encoding="utf-8"))
    await privacy_db.execute(
        """
        INSERT INTO shopping_checkout_attempt
            (sender_hash, attempt_id, state, generation_digest, encrypted_recipient, encrypted_payment, expires_at)
        VALUES ($1, $2, 'unknown', $3, $4, $5, now() + interval '24 hours')
        """, SENDER, uuid4(), bytes(32), ENCRYPTION.encrypt(b"local recipient"),
        ENCRYPTION.encrypt(b"local payment reference"),
    )
    await privacy_db.execute(
        """
        INSERT INTO shopping_checkout_approval
            (sender_hash, button_digest, review_digest, encrypted_choice, expires_at)
        VALUES ($1, $2, $2, $3, now() + interval '10 minutes')
        """, SENDER, bytes(32), ENCRYPTION.encrypt(b"local choice"),
    )
    recipient = ENCRYPTION.encrypt(b"synthetic sender")
    async with privacy_db.transaction():
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        reply = await privacy_reply(privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient)
        assert "resolve your payment" in reply
    assert await deletion_pending(privacy_db, SENDER)
    attempt = await privacy_db.fetchrow(
        "SELECT state, encrypted_recipient, encrypted_payment FROM shopping_checkout_attempt",
    )
    assert attempt["state"] == "unknown"
    assert attempt["encrypted_recipient"] is None
    assert ENCRYPTION.decrypt(attempt["encrypted_payment"]) == b"local payment reference"
    assert await privacy_db.fetchval("SELECT count(*) FROM shopping_checkout_approval") == 0
    assert not await purge_resolved_deletion(privacy_db, SENDER)
    await privacy_db.execute("UPDATE shopping_checkout_attempt SET state = 'failed', encrypted_payment = NULL")
    async with privacy_db.transaction():
        assert await purge_resolved_deletion(privacy_db, SENDER)
    assert await privacy_db.fetchval("SELECT count(*) FROM shopping_checkout_attempt") == 0


@pytest.mark.asyncio
async def test_cancelled_deletion_cannot_be_confirmed_later(privacy_db):
    from grocer_backend.privacy import privacy_reply

    recipient = ENCRYPTION.encrypt(b"synthetic sender")
    async with privacy_db.transaction():
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        response = await privacy_reply(privacy_db, SENDER, "Never mind", None, ENCRYPTION)
        assert "cancelled" in response
        assert await privacy_reply(privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient) is None
    assert await privacy_db.fetchval("SELECT count(*) FROM swiggy_connections") == 1


@pytest.mark.asyncio
async def test_active_delivery_requires_exact_terminal_detail_before_final_purge(privacy_db):
    from grocer_backend.privacy import (
        check_active_deliveries,
        deletion_pending,
        privacy_reply,
        reconcile_pending_deletion,
    )

    phase = "active"
    order_id = "synthetic-order-id"
    recipient = ENCRYPTION.encrypt(b"synthetic sender")

    async def provider(tool, arguments):
        if tool == "get_orders":
            assert arguments == {"orderType": "INSTAMART", "count": 20, "activeOnly": True}
            return {"hasMore": phase == "truncated", "orders": [{
                "orderId": order_id,
                "orderType": "INSTAMART",
                "isActive": True,
                "status": "packing",
                "createdAt": "2026-12-13",
                "totalAmount": 100.0,
                "items": [],
            }] if phase == "active" else []}
        assert tool == "get_order_details" and arguments == {"orderId": order_id}
        return {
            "orderId": order_id if phase != "wrong-order" else "different-order",
            "status": "packing" if phase == "unresolved" else "delivered",
            "totalBill": 100.0,
            "hasRefunds": False,
            "items": [],
            "bill": {"lineItems": [], "grandTotal": "₹100"},
        }

    async def check(known):
        return await check_active_deliveries(provider, known)

    async with privacy_db.transaction():
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        reply = await privacy_reply(
            privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient, check_delivery=check,
        )
        assert "resolve your payment or delivery" in reply
    assert await deletion_pending(privacy_db, SENDER)

    for phase in ("wrong-order", "unresolved", "truncated", "resolved"):
        await privacy_db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")
        async with privacy_db.transaction():
            finished = await reconcile_pending_deletion(privacy_db, SENDER, ENCRYPTION, check)
        assert finished == (phase == "resolved")
        assert await deletion_pending(privacy_db, SENDER) == (phase != "resolved")


@pytest.mark.asyncio
async def test_provider_failure_defers_disconnection_when_delivery_activity_is_unknown(privacy_db):
    import httpx

    from grocer_backend.privacy import (
        check_active_deliveries,
        deletion_pending,
        due_deletions,
        privacy_reply,
        reconcile_pending_deletion,
    )

    reachable = False
    recipient = ENCRYPTION.encrypt(b"synthetic sender")

    async def provider(tool, arguments):
        assert tool == "get_orders"
        if not reachable:
            raise httpx.ReadTimeout("synthetic timeout")
        return {"hasMore": False, "orders": []}

    async def check(known):
        return await check_active_deliveries(provider, known)

    async with privacy_db.transaction():
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        reply = await privacy_reply(
            privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient, check_delivery=check,
        )
        assert "resolve your payment or delivery" in reply
    assert await deletion_pending(privacy_db, SENDER)
    assert not await due_deletions(privacy_db)
    reachable = True
    await privacy_db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")
    assert await due_deletions(privacy_db) == [SENDER]
    async with privacy_db.transaction():
        assert await reconcile_pending_deletion(privacy_db, SENDER, ENCRYPTION, check)
    assert not await deletion_pending(privacy_db, SENDER)


@pytest.mark.asyncio
async def test_split_delivery_checks_make_progress_when_same_receipts_are_read_again(privacy_db):
    from grocer_backend.privacy import (
        check_active_deliveries,
        privacy_reply,
        reconcile_pending_deletion,
    )

    recipient = ENCRYPTION.encrypt(b"synthetic sender")
    confirmed_ids = ("split-a", "split-b")
    verified = []

    async def provider(tool, arguments):
        if tool == "get_orders":
            return {"hasMore": False, "orders": []}
        verified.append(arguments["orderId"])
        return {
            "orderId": arguments["orderId"],
            "status": "delivered",
            "totalBill": 100.0,
            "hasRefunds": False,
            "items": [],
            "bill": {"lineItems": [], "grandTotal": "₹100"},
        }

    async def check(known):
        return await check_active_deliveries(provider, known)

    async with privacy_db.transaction():
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        reply = await privacy_reply(
            privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient, check_delivery=check,
            confirmed_order_ids=confirmed_ids,
        )
        assert "resolve your payment or delivery" in reply
    assert verified == ["split-a"]

    await privacy_db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")
    async with privacy_db.transaction():
        assert await reconcile_pending_deletion(
            privacy_db, SENDER, ENCRYPTION, check, confirmed_order_ids=confirmed_ids,
        )
    assert verified == ["split-a", "split-b"]


@pytest.mark.asyncio
async def test_confirmed_checkout_ids_survive_receipt_expiry_during_pending_deletion(privacy_db):
    from grocer_backend.privacy import (
        DeliveryCheck,
        privacy_reply,
        reconcile_pending_deletion,
        retain_confirmed_delivery_ids,
    )

    recipient = ENCRYPTION.encrypt(b"synthetic sender")

    async def initial_check(_known):
        return DeliveryCheck(("existing-order",), complete=True, verified=("previously-delivered",))

    async with privacy_db.transaction():
        # No marker yet, so checkout must not create permanent privacy state.
        await retain_confirmed_delivery_ids(privacy_db, SENDER, ENCRYPTION, ("unrelated",))
        assert not await privacy_db.fetchval("SELECT true FROM shopper_deletion_pending")
        prompt = await privacy_reply(privacy_db, SENDER, "Delete my data", None, ENCRYPTION)
        assert isinstance(prompt, AddressPrompt)
        notice = await privacy_reply(
            privacy_db, SENDER, "", prompt.code, ENCRYPTION, recipient=recipient, check_delivery=initial_check,
        )
        assert "resolve your payment or delivery" in notice
    async with privacy_db.transaction():
        await retain_confirmed_delivery_ids(
            privacy_db, SENDER, ENCRYPTION, ("previously-delivered", "newly-confirmed", "existing-order"),
        )

    await privacy_db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")

    async def verify_after_receipt_expiry(known):
        assert known == ("existing-order", "newly-confirmed")
        return DeliveryCheck((), complete=True, verified=known)

    assert await reconcile_pending_deletion(privacy_db, SENDER, ENCRYPTION, verify_after_receipt_expiry)
    assert await privacy_db.fetchval("SELECT count(*) FROM swiggy_connections") == 0
