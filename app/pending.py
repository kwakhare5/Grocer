import base64
import hmac
import json
import logging
from dataclasses import dataclass, field
from uuid import UUID, uuid4

import asyncpg
from cryptography.fernet import Fernet, InvalidToken


class CorruptPendingRequest(Exception):
    pass


@dataclass(frozen=True)
class PendingClaim:
    request_id: bytes = field(repr=False)
    shopper_id: str = field(repr=False)
    payload: dict = field(repr=False)
    token: UUID = field(repr=False)


class PendingHandoff:
    def __init__(self, pool: asyncpg.Pool, effect_key: bytes) -> None:
        if len(effect_key) < 32:
            raise ValueError("effect_key must be at least 32 bytes")
        self._pool = pool
        self._effect_key = effect_key
        key = hmac.digest(effect_key, b"grocer-worker-url-v1", "sha256")
        self._cipher = Fernet(base64.urlsafe_b64encode(key))

    async def claim(self, lease_seconds: int = 60) -> PendingClaim | None:
        if not 0 < lease_seconds <= 60:
            raise ValueError("lease_seconds must be between 1 and 60")
        token = uuid4()
        async with self._pool.acquire() as connection:
            row = await connection.fetchrow(
                """WITH candidate AS (
                     SELECT p.event_hash FROM pending_requests p
                     WHERE p.expires_at > now() AND p.intake_sequence IS NOT NULL
                       AND EXISTS (SELECT 1 FROM intake_work original
                                   WHERE original.sequence_id = p.intake_sequence
                                     AND original.state = 'completed')
                       AND EXISTS (SELECT 1 FROM connect_outbound_effects effect
                                   WHERE effect.event_hash = p.event_hash AND effect.state = 'sent')
                       AND (p.handoff_state = 'ready' OR
                            (p.handoff_state = 'claimed' AND p.lease_until <= now()))
                       AND NOT EXISTS (SELECT 1 FROM pending_requests prior
                           WHERE prior.shopper_hash = p.shopper_hash AND prior.expires_at > now()
                             AND prior.handoff_state <> 'quarantined'
                             AND (prior.intake_sequence IS NULL OR prior.intake_sequence < p.intake_sequence))
                     ORDER BY p.intake_sequence FOR UPDATE OF p SKIP LOCKED LIMIT 1
                   )
                   UPDATE pending_requests p SET handoff_state = 'claimed', claim_token = $1,
                     lease_until = LEAST(now() + $2 * interval '1 second', p.expires_at)
                   FROM candidate WHERE p.event_hash = candidate.event_hash
                   RETURNING p.event_hash, p.shopper_hash, p.encrypted_request""",
                token, lease_seconds,
            )
        if row is None:
            return None
        try:
            request = self._decode(row["encrypted_request"])
            event_hash = hmac.digest(self._effect_key, request[0].encode(), "sha256")
            shopper_hash = hmac.digest(
                self._effect_key, b"pending-shopper" + bytes([0]) + request[1].encode(), "sha256"
            )
            if not hmac.compare_digest(event_hash, row["event_hash"]) or not hmac.compare_digest(
                shopper_hash, row["shopper_hash"]
            ):
                raise CorruptPendingRequest
        except CorruptPendingRequest:
            async with self._pool.acquire() as connection:
                await connection.execute(
                    """UPDATE pending_requests SET handoff_state = 'quarantined',
                       claim_token = NULL, lease_until = NULL
                       WHERE event_hash = $1 AND handoff_state = 'claimed' AND claim_token = $2""",
                    row["event_hash"], token,
                )
            logging.getLogger(__name__).error("A pending request was quarantined because it is invalid")
            raise
        return PendingClaim(row["event_hash"], request[1], request[2], token)

    def _decode(self, encrypted: bytes) -> tuple[str, str, dict]:
        try:
            request = json.loads(self._cipher.decrypt(encrypted))
            if (not isinstance(request, dict) or not isinstance(request.get("event_id"), str)
                    or not isinstance(request.get("shopper_id"), str)
                    or not isinstance(request.get("payload"), dict)):
                raise CorruptPendingRequest
            return request["event_id"], request["shopper_id"], request["payload"]
        except (InvalidToken, ValueError, UnicodeError, TypeError) as exc:
            raise CorruptPendingRequest from exc

    async def recover_existing(self, dedupe_key: bytes, sender_key: bytes) -> None:
        if len(dedupe_key) < 32 or len(sender_key) < 32:
            raise ValueError("recovery keys must be at least 32 bytes")
        async with self._pool.acquire() as connection:
            rows = await connection.fetch(
                """SELECT event_hash, shopper_hash, encrypted_request FROM pending_requests
                   WHERE intake_sequence IS NULL AND expires_at > now()
                     AND handoff_state <> 'quarantined'"""
            )
        for row in rows:
            try:
                event_id, sender, _ = self._decode(row["encrypted_request"])
                expected_event = hmac.digest(self._effect_key, event_id.encode(), "sha256")
                expected_shopper = hmac.digest(
                    self._effect_key, b"pending-shopper" + bytes([0]) + sender.encode(), "sha256"
                )
                if not hmac.compare_digest(expected_event, row["event_hash"]) or not hmac.compare_digest(
                    expected_shopper, row["shopper_hash"]
                ):
                    raise CorruptPendingRequest
                event_digest = hmac.digest(
                    dedupe_key, ("event" + chr(0) + event_id).encode(), "sha256"
                )
                sender_hash = hmac.digest(sender_key, sender.encode(), "sha256")
            except CorruptPendingRequest:
                await self._quarantine_existing(row["event_hash"])
                continue
            async with self._pool.acquire() as connection, connection.transaction():
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(encode($1::bytea, 'hex'), 0))",
                    row["shopper_hash"],
                )
                current = await connection.fetchrow(
                    """SELECT handoff_state FROM pending_requests WHERE event_hash = $1
                       AND intake_sequence IS NULL AND expires_at > now() FOR UPDATE""",
                    row["event_hash"],
                )
                if not current:
                    continue
                sequence = await connection.fetchval(
                    "SELECT sequence_id FROM intake_work WHERE event_digest = $1", event_digest
                )
                if sequence is None:
                    await connection.execute(
                        "UPDATE pending_requests SET handoff_state = 'quarantined' WHERE event_hash = $1",
                        row["event_hash"],
                    )
                    logging.getLogger(__name__).error("A pending request was quarantined: intake not found")
                    continue
                connected = await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.credentials WHERE sender_hash = $1)",
                    sender_hash,
                )
                state = current["handoff_state"] if connected and current["handoff_state"] == "claimed" else (
                    "ready" if connected else "waiting"
                )
                await connection.execute(
                    "UPDATE pending_requests SET intake_sequence = $2, handoff_state = $3 "
                    "WHERE event_hash = $1", row["event_hash"], sequence, state,
                )

    async def _quarantine_existing(self, request_id: bytes) -> None:
        async with self._pool.acquire() as connection:
            await connection.execute(
                """UPDATE pending_requests SET handoff_state = 'quarantined',
                   claim_token = NULL, lease_until = NULL WHERE event_hash = $1
                   AND intake_sequence IS NULL""", request_id,
            )
        logging.getLogger(__name__).error("A pending request was quarantined because it is invalid")

    async def release(self, claim: PendingClaim) -> bool:
        async with self._pool.acquire() as connection:
            result = await connection.fetchval(
                """UPDATE pending_requests SET handoff_state = 'ready', claim_token = NULL,
                   lease_until = NULL WHERE event_hash = $1 AND handoff_state = 'claimed'
                   AND claim_token = $2 AND lease_until > now() AND expires_at > now() RETURNING true""",
                claim.request_id, claim.token,
            )
        return result is True
