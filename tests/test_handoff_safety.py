import asyncio
import hashlib
import hmac
import os
import time
from pathlib import Path

import asyncpg
import pytest
from cryptography.fernet import Fernet

from app.connect import ConnectService
from app.pending import CorruptPendingRequest, PendingHandoff
from app.queue import Intake, WorkQueue
from app.worker import ConnectWorker


def test_same_batch_handoff_preserves_intake_order_and_redacts_repr() -> None:
    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            return {}

    class Outbound:
        async def send(self, sender: str, text: str) -> None:
            pass

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                             "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            key = b"synthetic-worker-key-32-bytes-long"
            service = ConnectService(dsn, "15550000000", oauth_client_id="synthetic",
                                     token_key=Fernet.generate_key(), provider=Provider())
            sender = "919876543238"
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.credentials (sender_hash, encrypted_tokens) VALUES ($1, $2)",
                    hmac.digest(service.sender_key, sender.encode(), "sha256"), b"encrypted",
                )
            events = sorted(("synthetic-batch-a", "synthetic-batch-b"),
                            key=lambda event: hmac.digest(key, event.encode(), hashlib.sha256), reverse=True)
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            assert await queue.enqueue_batch([
                Intake(events[0], sender, {"type": "text", "text": {"body": "first-private"}}),
                Intake(events[1], sender, {"type": "text", "text": {"body": "second-private"}}),
            ]) == [True, True]
            worker = ConnectWorker(queue, pool, key, service, Outbound())
            assert await worker.process_once() == "sent"
            assert await worker.process_once() == "sent"
            handoff = PendingHandoff(pool, key)
            claim = await handoff.claim()
            assert claim is not None and claim.payload["text"]["body"] == "first-private"
            assert sender not in repr(claim) and "first-private" not in repr(claim)
            assert await handoff.claim() is None
            assert await handoff.release(claim)
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE pending_requests SET intake_sequence = NULL, handoff_state = 'waiting' "
                    "WHERE event_hash = $1", claim.request_id,
                )
            restarted = PendingHandoff(pool, key)
            await restarted.recover_existing(b"synthetic-test-key-32-bytes-long!!", service.sender_key)
            recovered = await restarted.claim()
            assert recovered is not None and recovered.request_id == claim.request_id
            assert await restarted.release(recovered)
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE pending_requests SET encrypted_request = "
                    "(SELECT encrypted_request FROM pending_requests WHERE event_hash <> $1 "
                    "AND shopper_hash = (SELECT shopper_hash FROM pending_requests WHERE event_hash = $1) "
                    "LIMIT 1) WHERE event_hash = $1", claim.request_id,
                )
            with pytest.raises(CorruptPendingRequest):
                await restarted.claim()
            following = await restarted.claim()
            assert following is not None and following.payload["text"]["body"] == "second-private"
        finally:
            await pool.close()

    asyncio.run(run())


def test_expired_claim_cannot_activate_consent() -> None:
    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Outbound:
        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            return "synthetic-message"

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "015_oauth_consent.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            service = ConnectService(dsn, "15550000000", token_key=Fernet.generate_key(),
                                     consent_outbound=Outbound())
            sender = "919876543239"
            token = "C" * 43
            payload = {"type": "interactive", "context": {"id": "synthetic-message"},
                       "interactive": {"type": "button_reply",
                                       "button_reply": {"id": "oauth_confirm:" + token}}}
            sender_hash = hmac.digest(service.sender_key, sender.encode(), "sha256")
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.oauth_consents "
                    "(consent_hash, sender_hash, encrypted_tokens, message_id, state, expires_at) "
                    "VALUES ($1, $2, $3, 'synthetic-message', 'sent', now() + interval '10 minutes')",
                    hashlib.sha256(token.encode()).digest(), sender_hash, b"encrypted",
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            assert await queue.enqueue("synthetic-stale-consent", sender, payload)
            claim = await queue.claim()
            assert claim is not None
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' WHERE event_id = $1",
                    claim.event_id,
                )
            assert not await service.confirm_oauth(sender, payload, claim.event_id, claim.token)
            recovered = await queue.claim()
            assert recovered is not None and recovered.event_id == claim.event_id
            assert await queue.complete(recovered)
            async with pool.acquire() as conn:
                assert not await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.credentials WHERE sender_hash = $1)",
                    sender_hash,
                )
        finally:
            await pool.close()

    asyncio.run(run())


def test_uncertain_ack_blocks_handoff_until_intake_is_completed() -> None:
    from app.worker import OutboundUncertain

    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            return {}

    class Outbound:
        async def send(self, sender: str, text: str) -> None:
            raise OutboundUncertain

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                             "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            service = ConnectService(dsn, "15550000000", oauth_client_id="synthetic",
                                     token_key=Fernet.generate_key(), provider=Provider())
            sender = "919876543240"
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.credentials (sender_hash, encrypted_tokens) VALUES ($1, $2)",
                    hmac.digest(service.sender_key, sender.encode(), "sha256"), b"encrypted",
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            await queue.enqueue("synthetic-uncertain-ack", sender, {
                "type": "text", "text": {"body": "synthetic request"},
            })
            worker = ConnectWorker(queue, pool, b"synthetic-worker-key-32-bytes-long", service, Outbound())
            assert await worker.process_once() == "uncertain"
            assert await PendingHandoff(pool, b"synthetic-worker-key-32-bytes-long").claim() is None
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' WHERE event_id = $1",
                    "synthetic-uncertain-ack",
                )
            claim = await queue.claim()
            assert claim is not None and await queue.complete(claim)
            assert await PendingHandoff(pool, b"synthetic-worker-key-32-bytes-long").claim() is None
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE connect_outbound_effects SET state = 'rejected' WHERE event_hash = $1",
                    hmac.digest(b"synthetic-worker-key-32-bytes-long",
                                b"synthetic-uncertain-ack", "sha256"),
                )
            assert await PendingHandoff(pool, b"synthetic-worker-key-32-bytes-long").claim() is None
        finally:
            await pool.close()

    asyncio.run(run())


def test_consent_lease_expiring_while_waiting_for_lock_cannot_activate() -> None:
    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Outbound:
        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            return "synthetic-message"

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "014_pending_requests.sql",
                             "015_oauth_consent.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            key = b"synthetic-worker-key-32-bytes-long"
            service = ConnectService(dsn, "15550000000", token_key=Fernet.generate_key(),
                                     consent_outbound=Outbound(), pending_key=key)
            sender = "919876543241"
            token = "D" * 43
            payload = {"type": "interactive", "context": {"id": "synthetic-message"},
                       "interactive": {"type": "button_reply",
                                       "button_reply": {"id": "oauth_confirm:" + token}}}
            sender_hash = hmac.digest(service.sender_key, sender.encode(), "sha256")
            shopper_hash = hmac.digest(key, b"pending-shopper" + bytes([0]) + sender.encode(), "sha256")
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.oauth_consents "
                    "(consent_hash, sender_hash, encrypted_tokens, message_id, state, expires_at) "
                    "VALUES ($1, $2, $3, 'synthetic-message', 'sent', now() + interval '10 minutes')",
                    hashlib.sha256(token.encode()).digest(), sender_hash, b"encrypted",
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            assert await queue.enqueue("synthetic-lock-wait", sender, payload)
            claim = await queue.claim()
            assert claim is not None
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = clock_timestamp() + interval '3 seconds' "
                    "WHERE event_id = $1", claim.event_id,
                )
                async with conn.transaction():
                    await conn.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(encode($1::bytea, 'hex'), 0))",
                        shopper_hash,
                    )
                    task = asyncio.create_task(
                        service.confirm_oauth(sender, payload, claim.event_id, claim.token)
                    )
                    deadline = time.monotonic() + 2
                    waiting = False
                    while time.monotonic() < deadline:
                        waiting = await conn.fetchval(
                            "SELECT EXISTS(SELECT 1 FROM pg_locks "
                            "WHERE locktype = 'advisory' AND NOT granted)"
                        )
                        if waiting:
                            break
                        await asyncio.sleep(0.05)
                    assert waiting, "confirmation did not block on the advisory lock"
                    await asyncio.sleep(3.1)
                assert not await task
                assert not await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.credentials WHERE sender_hash = $1)",
                    sender_hash,
                )
                assert await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.oauth_consents WHERE sender_hash = $1)",
                    sender_hash,
                )
            recovered = await queue.claim()
            assert recovered is not None and recovered.event_id == claim.event_id
            assert await queue.complete(recovered)
        finally:
            await pool.close()

    asyncio.run(run())
