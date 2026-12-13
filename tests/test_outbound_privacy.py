"""Exercise durable outbound delivery with disposable PostgreSQL and simulated Meta."""

import asyncio
import hmac
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet

from grocer_backend.privacy import privacy_reply
from grocer_backend.swiggy_oauth import lock_shopper_connection
from grocer_backend.whatsapp_delivery import (
    AddressPrompt,
    WhatsAppDelivery,
    queue_reply,
)

SECRET = "synthetic-connect-secret"
PHONE = "916000000001"
OTHER = "916000000002"
SENDER = hmac.digest(SECRET.encode(), f"sender:{PHONE}".encode(), "sha256")


@pytest_asyncio.fixture
async def outbox():
    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    parsed = urlsplit(dsn)
    assert parsed.hostname == "127.0.0.1" and parsed.path == "/grocer_connect_test"
    schema = f"test_{uuid4().hex}"
    control = await asyncpg.connect(dsn)
    try:
        await control.execute(f"CREATE SCHEMA {schema}")
        async with asyncpg.create_pool(dsn, min_size=1, max_size=4, server_settings={"search_path": schema}) as db:
            for name in ("connect", "shopping", "privacy"):
                await db.execute(Path(f"db/local-{name}.sql").read_text(encoding="utf-8"))
            yield db
    finally:
        await control.execute(f"DROP SCHEMA {schema} CASCADE")
        await control.close()


@pytest.mark.asyncio
async def test_outbox_waits_for_privacy_deletion_and_still_services_other_shoppers(outbox):
    encryption = Fernet(Fernet.generate_key())
    recipient = encryption.encrypt(PHONE.encode())
    posts = []

    async def meta(request):
        payload = json.loads(request.content)
        posts.append((payload["to"], payload["text"]["body"]))
        return httpx.Response(200, json={"messages": [{"id": "synthetic"}]})

    delivery = WhatsAppDelivery(outbox, encryption, "test-sender", "synthetic-meta", httpx.MockTransport(meta))
    await outbox.execute(
        "INSERT INTO swiggy_connections VALUES ($1, $2, clock_timestamp() + interval '1 hour')",
        SENDER, encryption.encrypt(b"synthetic account"),
    )
    async with outbox.acquire() as db:
        await queue_reply(db, recipient, "Prior shopping reply", encryption)
        await queue_reply(db, encryption.encrypt(OTHER.encode()), "Unrelated reply", encryption)
        async with db.transaction():
            await lock_shopper_connection(db, SENDER)
            prompt = await privacy_reply(db, SENDER, "Delete my data", None, encryption)
            assert isinstance(prompt, AddressPrompt)
            assert await delivery.deliver_pending(SECRET) == {"sent": 1, "unconfirmed": 0}
            assert posts == [(OTHER, "Unrelated reply")]
            confirmation = await privacy_reply(
                db, SENDER, "", prompt.code, encryption, recipient=recipient, active_order=False,
            )
            assert isinstance(confirmation, str)
            await queue_reply(db, recipient, confirmation, encryption)
    assert await delivery.deliver_pending(SECRET) == {"sent": 1, "unconfirmed": 0}
    assert posts[-1][0] == PHONE and "disconnected Swiggy" in posts[-1][1]


@pytest.mark.asyncio
async def test_outbox_holds_shopper_lock_through_uncertain_send_and_never_retries(outbox):
    encryption = Fernet(Fernet.generate_key())
    entered = asyncio.Event()
    release = asyncio.Event()
    count = 0

    async def meta(request):
        nonlocal count
        count += 1
        entered.set()
        await release.wait()
        raise httpx.ReadTimeout("Synthetic uncertain delivery", request=request)

    delivery = WhatsAppDelivery(outbox, encryption, "test-sender", "synthetic-meta", httpx.MockTransport(meta))
    async with outbox.acquire() as db:
        await queue_reply(db, encryption.encrypt(PHONE.encode()), "One reply", encryption)

    first = asyncio.create_task(delivery.deliver_pending(SECRET))
    try:
        await asyncio.wait_for(entered.wait(), timeout=3)
        async with outbox.acquire() as db, db.transaction():
            key = int.from_bytes(SENDER[:4], "big", signed=True)
            assert not await db.fetchval("SELECT pg_try_advisory_xact_lock(638541072, $1)", key)
        assert await delivery.deliver_pending(SECRET) == {"sent": 0, "unconfirmed": 0}
    finally:
        release.set()
        result = await first
    assert result == {"sent": 0, "unconfirmed": 1}
    assert await delivery.deliver_pending(SECRET) == {"sent": 0, "unconfirmed": 0}
    assert count == 1
