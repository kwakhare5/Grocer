import asyncio
import hashlib
import hmac
import json
from dataclasses import dataclass
from uuid import UUID, uuid4

import asyncpg


@dataclass(frozen=True)
class Intake:
    event_id: str
    shopper_id: str
    payload: dict


@dataclass(frozen=True)
class Claim:
    event_id: str
    shopper_id: str
    payload: dict
    token: UUID


class WorkQueue:
    def __init__(self, pool: asyncpg.Pool, dedupe_key: bytes):
        if len(dedupe_key) < 32:
            raise ValueError("dedupe_key must be at least 32 bytes")
        self._pool = pool
        self._dedupe_key = dedupe_key

    def _digest(self, kind: str, value: str) -> bytes:
        return hmac.digest(self._dedupe_key, f"{kind}\0{value}".encode(), hashlib.sha256)

    async def expire(self) -> int:
        async with self._pool.acquire() as connection:
            rows = await connection.fetch(
                """
                UPDATE intake_work
                SET state = 'expired', claim_token = NULL, lease_until = NULL,
                    event_id = NULL, shopper_id = NULL, shopper_digest = NULL,
                    payload = NULL
                WHERE created_at <= now() - interval '24 hours'
                  AND state IN ('pending', 'claimed')
                RETURNING sequence_id
                """
            )
        return len(rows)

    async def run_expiry(self, stop: asyncio.Event, interval_seconds: float = 1) -> None:
        if not 0 < interval_seconds <= 60:
            raise ValueError("interval_seconds must be between 0 and 60")
        while not stop.is_set():
            await self.expire()
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
            except TimeoutError:
                continue

    async def enqueue(self, event_id: str, shopper_id: str, payload: dict) -> bool:
        return (await self.enqueue_batch([Intake(event_id, shopper_id, payload)]))[0]

    async def enqueue_batch(self, messages: list[Intake]) -> list[bool]:
        payloads = [json.dumps(message.payload) for message in messages]
        inserted = []
        await self.expire()
        async with self._pool.acquire() as connection, connection.transaction():
            shopper_digests = {
                message.shopper_id: self._digest("shopper", message.shopper_id)
                for message in messages
            }
            for digest in sorted(shopper_digests.values()):
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(encode($1::bytea, 'hex'), 0))",
                    digest,
                )
            for message, payload in zip(messages, payloads, strict=True):
                result = await connection.fetchval(
                    """
                    INSERT INTO intake_work
                        (event_digest, event_id, shopper_digest, shopper_id, payload)
                    VALUES ($1, $2, $3, $4, $5::jsonb)
                    ON CONFLICT (event_digest) DO NOTHING
                    RETURNING true
                    """,
                    self._digest("event", message.event_id),
                    message.event_id,
                    shopper_digests[message.shopper_id],
                    message.shopper_id,
                    payload,
                )
                inserted.append(result is True)
        return inserted

    async def claim(self, lease_seconds: int = 60) -> Claim | None:
        if not 0 < lease_seconds <= 60:
            raise ValueError("lease_seconds must be between 1 and 60")
        await self.expire()
        token = uuid4()
        async with self._pool.acquire() as connection:
            row = await connection.fetchrow(
                """
                WITH candidate AS (
                    SELECT w.sequence_id
                    FROM intake_work w
                    WHERE (w.state = 'pending'
                           OR (w.state = 'claimed' AND w.lease_until <= now()))
                      AND w.created_at > now() - interval '24 hours'
                      AND NOT EXISTS (
                          SELECT 1 FROM intake_work prior
                          WHERE prior.shopper_digest = w.shopper_digest
                            AND prior.sequence_id < w.sequence_id
                            AND prior.state IN ('pending', 'claimed')
                      )
                    ORDER BY w.sequence_id
                    FOR UPDATE OF w SKIP LOCKED
                    LIMIT 1
                )
                UPDATE intake_work w
                SET state = 'claimed', claim_token = $1,
                    lease_until = LEAST(now() + $2 * interval '1 second',
                                        w.created_at + interval '24 hours')
                FROM candidate
                WHERE w.sequence_id = candidate.sequence_id
                RETURNING w.event_id, w.shopper_id, w.payload
                """,
                token,
                lease_seconds,
            )
        if row is None:
            return None
        return Claim(row["event_id"], row["shopper_id"], json.loads(row["payload"]), token)

    async def complete(self, claim: Claim) -> bool:
        async with self._pool.acquire() as connection:
            result = await connection.fetchval(
                """
                UPDATE intake_work
                SET state = 'completed', claim_token = NULL, lease_until = NULL,
                    event_id = NULL, shopper_id = NULL, shopper_digest = NULL,
                    payload = NULL
                WHERE event_digest = $1 AND state = 'claimed' AND claim_token = $2
                  AND lease_until > now()
                  AND created_at > now() - interval '24 hours'
                RETURNING true
                """,
                self._digest("event", claim.event_id),
                claim.token,
            )
        return result is True
