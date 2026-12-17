import asyncio
import base64
import hmac
import json
import os
from pathlib import Path

import asyncpg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.main import RuntimeSettings, create_app
from app.pending import PendingHandoff
from app.queue import WorkQueue


def test_pre_handoff_pending_row_is_recovered_at_application_startup() -> None:
    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")
    dedupe = b"synthetic-test-key-32-bytes-long!!"
    effect = b"synthetic-worker-key-32-bytes-long"
    token_key = Fernet.generate_key()
    sender = "919876543242"
    event = "synthetic-legacy-event"
    payload = {"type": "text", "text": {"body": "synthetic legacy request"}}
    sender_key = hmac.digest(token_key, b"grocer-connect-sender-v1", "sha256")
    shopper_hash = hmac.digest(effect, b"pending-shopper" + bytes([0]) + sender.encode(), "sha256")
    event_hash = hmac.digest(effect, event.encode(), "sha256")
    cipher = Fernet(base64.urlsafe_b64encode(hmac.digest(effect, b"grocer-worker-url-v1", "sha256")))

    async def setup() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                             "014_pending_requests.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            queue = WorkQueue(pool, dedupe)
            assert await queue.enqueue(event, sender, payload)
            claim = await queue.claim()
            assert claim is not None and await queue.complete(claim)
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.credentials (sender_hash, encrypted_tokens) VALUES ($1, $2)",
                    hmac.digest(sender_key, sender.encode(), "sha256"), b"encrypted",
                )
                await conn.execute(
                    "INSERT INTO connect_outbound_effects (event_hash, state) VALUES ($1, 'sent')", event_hash
                )
                request = json.dumps({"event_id": event, "shopper_id": sender, "payload": payload}).encode()
                await conn.execute(
                    "INSERT INTO pending_requests (event_hash, shopper_hash, encrypted_request, expires_at) "
                    "VALUES ($1, $2, $3, now() + interval '1 hour')",
                    event_hash, shopper_hash, cipher.encrypt(request),
                )
                await conn.execute(Path("migrations/016_pending_handoff.sql").read_text())
        finally:
            await pool.close()

    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            raise AssertionError("no external provider call")

    class Outbound:
        async def send(self, sender: str, text: str) -> None:
            raise AssertionError("no outbound send")

    async def check() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            claim = await PendingHandoff(pool, effect).claim()
            assert claim is not None and claim.payload == payload
            async with pool.acquire() as conn:
                await conn.execute("UPDATE pending_requests SET expires_at = now() WHERE event_hash = $1",
                                   event_hash)
        finally:
            await pool.close()

    asyncio.run(setup())
    settings = RuntimeSettings(
        database_url=dsn, whatsapp_number="15550000000", whatsapp_phone_number_id="123456",
        oauth_client_id="synthetic-client", token_key=token_key, webhook_secret="synthetic",
        webhook_verify_token="synthetic", dedupe_key=dedupe, effect_key=effect,
    )
    with TestClient(create_app(settings, Provider(), Outbound())):
        asyncio.run(check())
