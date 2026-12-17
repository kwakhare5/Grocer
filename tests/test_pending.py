import asyncio
import hashlib
import hmac
import os
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest
from cryptography.fernet import Fernet

from app.connect import ConnectService
from app.queue import WorkQueue
from app.worker import ConnectWorker


def test_unconnected_request_is_acknowledged_and_durably_parked() -> None:
    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            return {}

    class Outbound:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []

        async def send(self, sender: str, text: str) -> None:
            self.sent.append((sender, text))

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                             "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                dsn, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=Provider(),
            )
            outbound = Outbound()
            worker = ConnectWorker(queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound)
            event = str(uuid4())
            assert await queue.enqueue(event, "919876543230", {
                "type": "text", "text": {"body": "find synthetic oats"}
            })
            assert await worker.process_once() == "sent"
            assert len(outbound.sent) == 1
            assert outbound.sent[0][1].lower().startswith("received")
            assert "connect" in outbound.sent[0][1].lower()
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT encrypted_request FROM pending_requests WHERE event_hash = $1",
                    hmac.digest(b"synthetic-worker-key-32-bytes-long", event.encode(), hashlib.sha256),
                )
                assert len(rows) == 1
                assert b"synthetic oats" not in bytes(rows[0][0])
            assert not await queue.enqueue(event, "919876543230", {})
            assert await worker.process_once() == "idle"
            assert len(outbound.sent) == 1
            sender_hash = hmac.digest(service.sender_key, b"919876543230", "sha256")
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.credentials (sender_hash, encrypted_tokens) "
                    "VALUES ($1, $2) ON CONFLICT (sender_hash) DO UPDATE "
                    "SET encrypted_tokens = EXCLUDED.encrypted_tokens",
                    sender_hash, b"synthetic-encrypted-token",
                )
            assert await queue.enqueue(str(uuid4()), "919876543230", {
                "type": "text", "text": {"body": "find synthetic rice"}
            })
            assert await worker.process_once() == "sent"
            assert outbound.sent[1][1].lower().startswith("received")
            assert "connect your" not in outbound.sent[1][1].lower()
            async with pool.acquire() as conn:
                event_hash = hmac.digest(
                    b"synthetic-worker-key-32-bytes-long", event.encode(), hashlib.sha256
                )
                await conn.execute(
                    "UPDATE pending_requests SET expires_at = now() WHERE event_hash = $1",
                    event_hash,
                )
            await worker.purge_expired()
            async with pool.acquire() as conn:
                assert not await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM pending_requests WHERE event_hash = $1)",
                    event_hash,
                )
        finally:
            await pool.close()

    asyncio.run(run())
