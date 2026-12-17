import asyncio
import base64
import hashlib
import hmac
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import asyncpg
import pytest
from cryptography.fernet import Fernet

from app import queue
from app.connect import ConnectService
from app.worker import ConnectWorker, OutboundUncertain


@pytest.fixture
def database_url() -> str:
    value = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not value:
        pytest.skip("disposable PostgreSQL not configured")
    parsed = urlparse(value)
    if (
        parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.path != "/worker_test"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("WORKER_TEST_DATABASE_URL must target local worker_test")
    return value


class OAuthProvider:
    async def exchange(self, code: str, verifier: str) -> dict[str, object]:
        return {}


class Outbound:
    def __init__(self, fail: bool = False) -> None:
        self.sent: list[tuple[str, str]] = []
        self.fail = fail

    async def send(self, sender: str, text: str) -> None:
        self.sent.append((sender, text))
        if self.fail:
            raise OutboundUncertain


def test_worker_delivers_once_and_never_sends_to_wrong_sender(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            outbound = Outbound()
            worker = ConnectWorker(work_queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound)
            link = await service.start("+919876543210")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543211", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            assert await worker.process_once() == "rejected"
            assert outbound.sent == []
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543210", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            assert await worker.process_once() == "sent"
            assert len(outbound.sent) == 1
            assert outbound.sent[0][0] == "919876543210"
            assert outbound.sent[0][1].startswith("https://mcp.swiggy.com/auth/authorize?")
            assert not await work_queue.enqueue(event, "919876543210", {})
            assert await worker.process_once() == "idle"
        finally:
            await pool.close()

    asyncio.run(run())


def test_uncertain_outbound_is_not_retried_or_overtaken(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            outbound = Outbound(fail=True)
            worker = ConnectWorker(work_queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound)
            link = await service.start("+919876543212")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543212", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            assert await work_queue.enqueue(str(uuid4()), "919876543212", {
                "type": "text", "text": {"body": "hello"}
            })
            assert await worker.process_once() == "uncertain"
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            assert await worker.process_once() == "uncertain"
            assert len(outbound.sent) == 1
            assert await work_queue.claim() is None
        finally:
            await pool.close()

    asyncio.run(run())


def test_crash_after_outbound_attempt_stays_uncertain(database_url: str) -> None:
    class CrashingOutbound(Outbound):
        async def send(self, sender: str, text: str) -> None:
            self.sent.append((sender, text))
            raise RuntimeError("synthetic process failure")

    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            outbound = CrashingOutbound()
            worker = ConnectWorker(work_queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound)
            link = await service.start("+919876543213")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543213", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            with pytest.raises(RuntimeError, match="synthetic process failure"):
                await worker.process_once()
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            assert await worker.process_once() == "uncertain"
            assert len(outbound.sent) == 1
        finally:
            await pool.close()

    asyncio.run(run())


def test_sent_effect_survives_expired_queue_lease(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            event = str(uuid4())

            class SlowOutbound(Outbound):
                async def send(self, sender: str, text: str) -> None:
                    self.sent.append((sender, text))
                    async with pool.acquire() as conn:
                        await conn.execute(
                            "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                            "WHERE event_id = $1", event
                        )

            outbound = SlowOutbound()
            worker = ConnectWorker(
                work_queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound
            )
            link = await service.start("+919876543214")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            assert await work_queue.enqueue(event, "919876543214", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            assert await worker.process_once() == "sent"
            assert await worker.process_once() == "sent"
            assert len(outbound.sent) == 1
        finally:
            await pool.close()

    asyncio.run(run())


def test_restart_recovers_reserved_pre_send_work(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            effect_key = b"synthetic-worker-key-32-bytes-long"
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            link = await service.start("+919876543215")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543215", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            abandoned = await work_queue.claim()
            assert abandoned is not None
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO connect_outbound_effects (event_hash, state) VALUES ($1, 'reserved')",
                    hmac.digest(effect_key, event.encode(), hashlib.sha256),
                )
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            outbound = Outbound()
            restarted = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            assert await restarted.process_once() == "sent"
            assert len(outbound.sent) == 1
            assert not await work_queue.complete(abandoned)
        finally:
            await pool.close()

    asyncio.run(run())


def test_restart_recovers_encrypted_ready_link_without_reconsuming(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            effect_key = b"synthetic-worker-key-32-bytes-long"
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            link = await service.start("+919876543216")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543216", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            assert await work_queue.claim() is not None
            url = await service.begin_oauth(token, "919876543216")
            assert url is not None
            key = hmac.digest(effect_key, b"grocer-worker-url-v1", "sha256")
            encrypted = Fernet(base64.urlsafe_b64encode(key)).encrypt(url.encode())
            assert url.encode() not in encrypted
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO connect_outbound_effects (event_hash, state, encrypted_url) "
                    "VALUES ($1, 'ready', $2)",
                    hmac.digest(effect_key, event.encode(), hashlib.sha256), encrypted,
                )
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            outbound = Outbound()
            restarted = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            assert await restarted.process_once() == "sent"
            assert outbound.sent == [("919876543216", url)]
            assert await service.begin_oauth(token, "919876543216") is None
        finally:
            await pool.close()

    asyncio.run(run())


def test_expired_ready_link_is_never_sent_and_is_purged(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            effect_key = b"synthetic-worker-key-32-bytes-long"
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            event = str(uuid4())
            event_hash = hmac.digest(effect_key, event.encode(), hashlib.sha256)
            assert await work_queue.enqueue(event, "919876543217", {
                "type": "text", "text": {"body": "connect " + "A" * 43}
            })
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO connect_outbound_effects "
                    "(event_hash, state, encrypted_url, created_at) "
                    "VALUES ($1, 'ready', $2, now() - interval '11 minutes')",
                    event_hash, b"synthetic-encrypted-link",
                )
            outbound = Outbound()
            worker = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            assert await worker.process_once() == "rejected"
            assert outbound.sent == []
            async with pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT state, encrypted_url FROM connect_outbound_effects WHERE event_hash = $1",
                    event_hash,
                )
            assert row["state"] == "rejected"
            assert row["encrypted_url"] is None
            assert await worker.process_once() == "idle"
        finally:
            await pool.close()

    asyncio.run(run())


def test_preparation_failure_rolls_back_handoff_and_restarts(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            effect_key = b"synthetic-worker-key-32-bytes-long"
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            link = await service.start("+919876543218")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543218", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            async with pool.acquire() as conn:
                await conn.execute("""
                    CREATE FUNCTION synthetic_fail_ready() RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        IF NEW.state = 'ready' THEN RAISE EXCEPTION 'synthetic crash'; END IF;
                        RETURN NEW;
                    END $$;
                    CREATE TRIGGER synthetic_fail_ready BEFORE UPDATE ON connect_outbound_effects
                    FOR EACH ROW EXECUTE FUNCTION synthetic_fail_ready();
                """)
            outbound = Outbound()
            worker = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            with pytest.raises(asyncpg.RaiseError, match="synthetic crash"):
                await worker.process_once()
            async with pool.acquire() as conn:
                assert await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.handoffs WHERE token_hash = $1)",
                    hashlib.sha256(token.encode()).digest(),
                )
                assert await conn.fetchval(
                    "SELECT state FROM connect_outbound_effects WHERE event_hash = $1",
                    hmac.digest(effect_key, event.encode(), hashlib.sha256),
                ) == "reserved"
                await conn.execute("""
                    DROP TRIGGER synthetic_fail_ready ON connect_outbound_effects;
                    DROP FUNCTION synthetic_fail_ready();
                """)
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            restarted = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            assert await restarted.process_once() == "sent"
            assert len(outbound.sent) == 1
        finally:
            await pool.close()

    asyncio.run(run())


def test_expiry_purge_rejects_ready_but_preserves_uncertain_send(database_url: str) -> None:
    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            effect_key = b"synthetic-worker-key-32-bytes-long"
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=Fernet.generate_key(), provider=OAuthProvider(),
            )
            first, ambiguous = str(uuid4()), str(uuid4())
            assert await work_queue.enqueue(first, "919876543219", {"type": "text"})
            hashes = [
                hmac.digest(effect_key, event.encode(), hashlib.sha256)
                for event in (first, ambiguous)
            ]
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO connect_outbound_effects "
                    "(event_hash, state, encrypted_url, created_at) VALUES "
                    "($1, 'ready', $3, now() - interval '11 minutes'), "
                    "($2, 'sending', NULL, now() - interval '11 minutes')",
                    hashes[0], hashes[1], b"synthetic-encrypted-link",
                )
            outbound = Outbound()
            worker = ConnectWorker(work_queue, pool, effect_key, service, outbound)
            await worker.purge_expired()
            assert await worker.process_once() == "rejected"
            assert outbound.sent == []
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT event_hash, state, encrypted_url FROM connect_outbound_effects "
                    "WHERE event_hash = ANY($1::bytea[])", hashes,
                )
            by_hash = {row["event_hash"]: row for row in rows}
            assert by_hash[hashes[0]]["state"] == "rejected"
            assert by_hash[hashes[0]]["encrypted_url"] is None
            assert by_hash[hashes[1]]["state"] == "sending"
        finally:
            await pool.close()

    asyncio.run(run())


def test_os_process_death_after_send_attempt_never_retries(database_url: str, tmp_path: Path) -> None:
    import subprocess
    import sys
    import time

    marker = tmp_path / "outbound-attempted"
    token_key = base64.urlsafe_b64encode(b"synthetic-test-key-32-bytes-long!!"[:32])
    child_code = r"""
import asyncio
import sys
from pathlib import Path
import asyncpg
from app.connect import ConnectService
from app.queue import WorkQueue
from app.worker import ConnectWorker

class Provider:
    async def exchange(self, code, verifier):
        return {}

class Outbound:
    async def send(self, sender, text):
        Path(sys.argv[2]).write_text("attempted")
        await asyncio.Event().wait()

async def run():
    pool = await asyncpg.create_pool(sys.argv[1])
    queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
    service = ConnectService(sys.argv[1], "15550000000", oauth_client_id="synthetic",
                             token_key=sys.argv[3].encode(), provider=Provider())
    worker = ConnectWorker(queue, pool, b"synthetic-worker-key-32-bytes-long", service, Outbound())
    await worker.process_once()

asyncio.run(run())
"""

    async def run() -> None:
        pool = await asyncpg.create_pool(database_url)
        child = None
        try:
            async with pool.acquire() as conn:
                for migration in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", migration).read_text())
            work_queue = queue.WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            service = ConnectService(
                database_url, "15550000000", oauth_client_id="synthetic",
                token_key=token_key, provider=OAuthProvider(),
            )
            link = await service.start("+919876543229")
            token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            event = str(uuid4())
            assert await work_queue.enqueue(event, "919876543229", {
                "type": "text", "text": {"body": f"connect {token}"}
            })
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-c", child_code, database_url, str(marker), token_key.decode(),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            deadline = time.monotonic() + 10
            while not marker.exists() and child.returncode is None and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            assert marker.exists(), "child did not reach outbound boundary"
            child.kill()
            await asyncio.wait_for(child.wait(), timeout=10)
            async with pool.acquire() as conn:
                await conn.execute(
                    "UPDATE intake_work SET lease_until = now() - interval '1 second' "
                    "WHERE event_id = $1", event
                )
            outbound = Outbound()
            restarted = ConnectWorker(
                work_queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound
            )
            assert await restarted.process_once() == "uncertain"
            assert outbound.sent == []
        finally:
            if child is not None and child.returncode is None:
                child.kill()
                await asyncio.wait_for(child.wait(), timeout=10)
            await pool.close()

    asyncio.run(run())
