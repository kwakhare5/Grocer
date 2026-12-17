import asyncio
import os
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import pytest


@pytest.fixture(autouse=True)
def ensure_disposable_database():
    value = os.environ.get("TEST_DATABASE_URL")
    if value:
        parsed = urlparse(value)
        if (
            parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.path != "/queue_test"
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("TEST_DATABASE_URL must target local queue_test")


def test_durable_deduplication_and_ordered_claims():
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue

    async def scenario():
        dsn = os.environ["TEST_DATABASE_URL"]
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as connection:
                await connection.execute(
                    Path("migrations/011_durable_queue.sql").read_text()
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            prefix = str(uuid4())
            event1, event2, event3 = (prefix + str(i) for i in range(3))
            shopper_a, shopper_b = prefix + "a", prefix + "b"
            assert await queue.enqueue(event1, shopper_a, {"body": "first"})
            assert not await queue.enqueue(event1, shopper_a, {"body": "first"})
            assert await queue.enqueue(event2, shopper_a, {"body": "second"})
            assert await queue.enqueue(event3, shopper_b, {"body": "other"})
            first, other = await asyncio.gather(queue.claim(), queue.claim())
            assert {first.event_id, other.event_id} == {event1, event3}
            assert await queue.claim() is None
            a = first if first.event_id == event1 else other
            b = other if first.event_id == event1 else first
            assert await queue.complete(a)
            assert await queue.complete(b)
            second = await queue.claim()
            assert second.event_id == event2
            assert not await queue.complete(a)
            assert await queue.complete(second)
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_expired_claim_recovers_and_rejects_stale_completion():
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue

    async def scenario():
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(
                    Path("migrations/011_durable_queue.sql").read_text()
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            event = str(uuid4())
            assert await queue.enqueue(event, event, {"message": "synthetic"})
            stale = await queue.claim(lease_seconds=1)
            await asyncio.sleep(1.1)
            recovered = await WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!").claim()
            assert recovered.event_id == event
            assert recovered.payload == {"message": "synthetic"}
            assert not await queue.complete(stale)
            assert await queue.complete(recovered)
            assert not await queue.enqueue(event, event, {"message": "synthetic"})
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_batch_is_atomic_and_preserves_message_order():
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import Intake, WorkQueue

    async def scenario():
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(
                    Path("migrations/011_durable_queue.sql").read_text()
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            prefix = str(uuid4())
            first = Intake(prefix + "1", prefix, {"body": "first"})
            invalid = Intake(prefix + "2", prefix, {"number": float("nan")})
            with pytest.raises(asyncpg.PostgresError):
                await queue.enqueue_batch([first, invalid])
            assert await queue.claim() is None
            second = Intake(prefix + "2", prefix, {"body": "second"})
            assert await queue.enqueue_batch([first, second, first]) == [True, True, False]
            claim = await queue.claim()
            assert claim.event_id == first.event_id
            assert await queue.complete(claim)
            claim = await queue.claim()
            assert claim.event_id == second.event_id
            assert await queue.complete(claim)
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_expiration_erases_identity_and_invalidates_live_claim():
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue

    async def scenario():
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(
                    Path("migrations/011_durable_queue.sql").read_text()
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            prefix = str(uuid4())
            active, pending = prefix + "active", prefix + "pending"
            assert await queue.enqueue(active, prefix, {"address": "synthetic"})
            assert await queue.enqueue(pending, prefix, {"address": "synthetic"})
            claim = await queue.claim()
            async with pool.acquire() as connection:
                ids = await connection.fetch(
                    "SELECT sequence_id FROM intake_work WHERE event_id = ANY($1::text[])",
                    [active, pending],
                )
                await connection.execute(
                    "UPDATE intake_work SET created_at = now() - interval '25 hours' "
                    "WHERE event_id = ANY($1::text[])",
                    [active, pending],
                )
            assert not await queue.complete(claim)
            assert await queue.expire() == 2
            assert not await queue.enqueue(pending, prefix, {"address": "synthetic"})
            assert not await queue.complete(claim)
            async with pool.acquire() as connection:
                rows = await connection.fetch(
                    "SELECT state, event_id, shopper_id, shopper_digest, payload "
                    "FROM intake_work WHERE sequence_id = ANY($1::bigint[])",
                    [row["sequence_id"] for row in ids],
                )
            assert {row["state"] for row in rows} == {"expired"}
            assert all(
                row["event_id"] is None
                and row["shopper_id"] is None
                and row["shopper_digest"] is None
                and row["payload"] is None
                for row in rows
            )
            abandoned = prefix + "abandoned"
            assert await queue.enqueue(abandoned, prefix, {"address": "synthetic"})
            stale = await queue.claim()
            async with pool.acquire() as connection:
                await connection.execute(
                    "UPDATE intake_work SET created_at = now() - interval '25 hours', "
                    "lease_until = now() - interval '1 second' WHERE event_id = $1",
                    abandoned,
                )
            assert await queue.expire() == 1
            assert not await queue.complete(stale)
            assert await queue.claim() is None
            assert not await queue.enqueue(abandoned, prefix, {"address": "synthetic"})
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_expiry_loop_runs_without_intake_and_rejects_unbounded_leases():
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue

    async def scenario():
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(
                    Path("migrations/011_durable_queue.sql").read_text()
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            event = str(uuid4())
            assert await queue.enqueue(event, event, {"address": "synthetic"})
            with pytest.raises(ValueError):
                await queue.claim(61)
            async with pool.acquire() as connection:
                await connection.execute(
                    "UPDATE intake_work SET created_at = now() - interval '23 hours 59 minutes' "
                    "WHERE event_id = $1",
                    event,
                )
            claim = await queue.claim(60)
            async with pool.acquire() as connection:
                assert await connection.fetchval(
                    "SELECT lease_until <= created_at + interval '24 hours' "
                    "FROM intake_work WHERE event_id = $1",
                    event,
                )
                await connection.execute(
                    "UPDATE intake_work SET created_at = now() - interval '25 hours' "
                    "WHERE event_id = $1",
                    event,
                )
            stop = asyncio.Event()
            task = asyncio.create_task(queue.run_expiry(stop, 0.05))
            await asyncio.sleep(0.2)
            stop.set()
            await task
            assert not await queue.complete(claim)
            async with pool.acquire() as connection:
                assert await connection.fetchval(
                    "SELECT count(*) FROM intake_work WHERE event_id = $1", event
                ) == 0
            assert not await queue.enqueue(event, event, {"address": "synthetic"})
        finally:
            await pool.close()

    asyncio.run(scenario())
