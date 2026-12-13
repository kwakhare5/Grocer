"""Durable and opt-out-aware delivery milestone notices for orders Grocer placed."""

import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from grocer_backend.swiggy_oauth import StoredTokens, lock_shopper_connection
from grocer_backend.tracking import DeliveryStatus, Identifier, TrackingUnavailable

PollDelivery = Callable[[asyncpg.Connection, bytes, str, str], Awaitable[DeliveryStatus]]
SendMilestone = Callable[[str, str], Awaitable[None]]
NotificationsEnabled = Callable[[asyncpg.Connection, bytes], Awaitable[bool]]

_STAGE = {
    "Confirmed": 1, "Accepted": 1, "Packing": 1, "Packed": 1, "Ready for pickup": 1,
    "Picked up": 2, "Out for delivery": 2, "On the way": 2,
    "Delivered": 3, "Completed": 3,
}
_NOTICE = {
    1: "Swiggy confirmed your Instamart order.",
    2: "Your Swiggy Instamart order is on the way.",
    3: "Swiggy marked your Instamart order as delivered.",
}
_SHOPPER_LOCK = 638541072
_RETRY_DELAY = timedelta(minutes=5)


class _Target(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    generation: str = Field(pattern=r"^[0-9a-f]{32}$")
    order_id: Identifier
    address_id: Identifier


def _retry_after(response: httpx.Response) -> timedelta:
    header = response.headers.get("retry-after", "").strip()
    if response.status_code == 429 and header:
        if header.isascii() and header.isdecimal() and len(header) < 10:
            return max(_RETRY_DELAY, timedelta(seconds=int(header)))
        try:
            deadline = parsedate_to_datetime(header)
            if deadline.tzinfo is not None:
                return max(_RETRY_DELAY, deadline - datetime.now(UTC))
        except (TypeError, ValueError, OverflowError):
            pass
    return _RETRY_DELAY


class DeliveryMilestones:
    def __init__(self, pool: asyncpg.Pool, secret: str, encryption: Fernet) -> None:
        self._pool = pool
        self._secret = secret.encode()
        self._encryption = encryption

    async def register(
        self, db: asyncpg.Connection, sender_hash: bytes, recipient: str, generation: str,
        *, order_id: str, address_id: str,
    ) -> None:
        """Pass only checkout-confirmed IDs and a recipient from verified inbound."""
        recipient_hash = hmac.digest(self._secret, f"sender:{recipient}".encode(), hashlib.sha256)
        if not hmac.compare_digest(recipient_hash, sender_hash):
            raise ValueError("Delivery recipient does not match the verified sender")
        target = _Target(generation=generation, order_id=order_id, address_id=address_id)
        digest_input = json.dumps([sender_hash.hex(), generation, order_id], separators=(",", ":"))
        digest = hmac.digest(self._secret, f"delivery:v1:{digest_input}".encode(), hashlib.sha256)
        async with db.transaction():
            await lock_shopper_connection(db, sender_hash)
            if await self._generation(db, sender_hash) != generation:
                return
            await db.execute(
                """
                INSERT INTO delivery_tracking (sender_hash, order_digest, encrypted_target, encrypted_recipient)
                VALUES ($1, $2, $3, $4) ON CONFLICT (sender_hash, order_digest) DO NOTHING
                """,
                sender_hash, digest, self._encryption.encrypt(target.model_dump_json().encode()),
                self._encryption.encrypt(recipient.encode()),
            )

    async def scrub_expired(self) -> None:
        await self._pool.execute("DELETE FROM delivery_tracking WHERE expires_at <= clock_timestamp()")

    async def process_due(
        self, poll: PollDelivery, send: SendMilestone, notifications_enabled: NotificationsEnabled,
        *, ready: NotificationsEnabled | None = None,
    ) -> None:
        await self.scrub_expired()
        async with self._pool.acquire() as db:
            rows = await db.fetch(
                """
                SELECT sender_hash, order_digest FROM delivery_tracking
                WHERE encrypted_target IS NOT NULL AND next_poll_at <= clock_timestamp()
                ORDER BY next_poll_at LIMIT 2
                """
            )
            for row in rows:
                sender = row["sender_hash"]
                key = int.from_bytes(sender[:4], "big", signed=True)
                if not await db.fetchval("SELECT pg_try_advisory_lock($1, $2)", _SHOPPER_LOCK, key):
                    continue
                try:
                    if ready is None or await ready(db, sender):
                        await self._observe(db, sender, row["order_digest"], poll, send, notifications_enabled)
                finally:
                    await db.execute("SELECT pg_advisory_unlock($1, $2)", _SHOPPER_LOCK, key)

    async def _generation(self, db: asyncpg.Connection, sender: bytes) -> str | None:
        encrypted = await db.fetchval("SELECT encrypted_tokens FROM swiggy_connections WHERE sender_hash = $1", sender)
        if encrypted is None:
            return None
        try:
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(encrypted))
        except (InvalidToken, ValidationError):
            return None
        return tokens.cart_generation

    async def _stop(self, db: asyncpg.Connection, sender: bytes, digest: bytes) -> None:
        await db.execute(
            """
            UPDATE delivery_tracking SET encrypted_target = NULL, encrypted_recipient = NULL
            WHERE sender_hash = $1 AND order_digest = $2
            """,
            sender, digest,
        )

    async def _observe(
        self, db: asyncpg.Connection, sender: bytes, digest: bytes,
        poll: PollDelivery, send: SendMilestone, notifications_enabled: NotificationsEnabled,
    ) -> None:
        # Reserve a recovery delay before calling Swiggy. A terminated worker will not poll in a tight loop.
        row = await db.fetchrow(
            """
            UPDATE delivery_tracking SET next_poll_at = clock_timestamp() + $3::interval
            WHERE sender_hash = $1 AND order_digest = $2 AND encrypted_target IS NOT NULL
              AND next_poll_at <= clock_timestamp() AND expires_at > clock_timestamp()
            RETURNING encrypted_target, encrypted_recipient, last_milestone
            """,
            sender, digest, _RETRY_DELAY,
        )
        if row is None:
            return
        try:
            target = _Target.model_validate_json(self._encryption.decrypt(row["encrypted_target"]))
            recipient = self._encryption.decrypt(row["encrypted_recipient"]).decode()
        except (InvalidToken, UnicodeError, ValidationError):
            await self._stop(db, sender, digest)
            return
        if await self._generation(db, sender) != target.generation:
            await self._stop(db, sender, digest)
            return
        try:
            observed = await poll(db, sender, target.order_id, target.address_id)
        except httpx.HTTPStatusError as error:
            if error.response.status_code == 429:
                await db.execute(
                    """
                    UPDATE delivery_tracking SET
                        next_poll_at = greatest(next_poll_at, clock_timestamp() + $2::interval)
                    WHERE sender_hash = $1 AND encrypted_target IS NOT NULL
                    """,
                    sender, _retry_after(error.response),
                )
            return
        except (httpx.HTTPError, TimeoutError, TrackingUnavailable, ValidationError):
            return
        if observed.orderId != target.order_id:
            return
        stage = _STAGE.get(observed.status, 0)
        # This update commits before delivery. A lost Meta response cannot cause a resend.
        claimed = await db.fetchval(
            """
            UPDATE delivery_tracking SET
                last_milestone = greatest(last_milestone, $3::smallint),
                next_poll_at = clock_timestamp() + $4::interval,
                encrypted_target = CASE WHEN $5 THEN NULL ELSE encrypted_target END,
                encrypted_recipient = CASE WHEN $5 THEN NULL ELSE encrypted_recipient END
            WHERE sender_hash = $1 AND order_digest = $2 AND expires_at > clock_timestamp()
            RETURNING true
            """,
            sender, digest, stage, timedelta(seconds=max(25, observed.pollIntervalSec)), observed.terminal,
        )
        if claimed and stage > row["last_milestone"] and await notifications_enabled(db, sender):
            try:
                await send(recipient, _NOTICE[stage])
            except (httpx.HTTPError, TimeoutError, ValidationError):
                # At most one external attempt, regardless of its outcome.
                return
