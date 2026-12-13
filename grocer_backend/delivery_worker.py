"""Connect confirmed checkout receipts to the signed delivery recovery worker."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from uuid import UUID

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import JsonValue

from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.checkout_flow import CheckoutFlow, CheckoutNotice
from grocer_backend.delivery_milestones import (
    DeliveryMilestones,
    PollDelivery,
    SendMilestone,
)
from grocer_backend.privacy import deletion_pending, notifications_enabled
from grocer_backend.swiggy_oauth import StoredTokens
from grocer_backend.tracking import (
    DeliveryStatus,
    TrackingUnavailable,
    get_delivery_status,
)

SwiggyToolCall = Callable[[httpx.AsyncClient, str, str, dict[str, JsonValue]], Awaitable[JsonValue]]
RefreshSwiggy = Callable[[httpx.AsyncClient, asyncpg.Connection, bytes, StoredTokens], Awaitable[StoredTokens]]


def delivery_status_poll(
    encryption: Fernet, transport: httpx.AsyncBaseTransport | None,
    *, call: SwiggyToolCall, refresh: RefreshSwiggy, reconnect: type[Exception],
    unavailable: tuple[type[Exception], ...] = (),
) -> PollDelivery:
    """Use the existing Swiggy read, refresh, and throttle behavior during delivery recovery."""
    async def poll(db: asyncpg.Connection, sender: bytes, order_id: str, address_id: str) -> DeliveryStatus:
        row = await db.fetchrow(
            "SELECT encrypted_tokens, access_expires_at FROM swiggy_connections WHERE sender_hash = $1",
            sender,
        )
        if row is None:
            raise TrackingUnavailable

        try:
            tokens = StoredTokens.model_validate_json(encryption.decrypt(row["encrypted_tokens"]))
            async with httpx.AsyncClient(transport=transport, timeout=5, follow_redirects=False) as client:
                async def request(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                    return await call(client, tokens.access_token, name, arguments)

                refreshed = row["access_expires_at"] <= datetime.now(UTC)
                if refreshed:
                    tokens = await refresh(client, db, sender, tokens)
                try:
                    return await get_delivery_status(request, order_id, address_id)
                except reconnect:
                    if refreshed:
                        raise
                    tokens = await refresh(client, db, sender, tokens)
                    return await get_delivery_status(request, order_id, address_id)
        except (InvalidToken, reconnect, *unavailable):
            raise TrackingUnavailable from None

    return poll


class DeliveryMilestoneWorker:
    def __init__(
        self, pool: asyncpg.Pool, secret: str, encryption: Fernet,
        checkout: CheckoutFlow, poll: PollDelivery, send: SendMilestone,
    ) -> None:
        self._pool = pool
        self._encryption = encryption
        self._checkout = checkout
        self._store = DeliveryMilestones(pool, secret, encryption)
        self._poll = poll
        self._send = send

    async def on_confirmed(self, db: asyncpg.Connection, generation: str, notice: CheckoutNotice) -> None:
        if notice.order_ids:
            await self.register_confirmed(
                db, notice.sender_hash, notice.encrypted_recipient, generation, notice.attempt_id, notice.address_id,
            )

    async def register_confirmed(
        self, db: asyncpg.Connection, sender: bytes, encrypted_recipient: bytes | None,
        generation: str, attempt_id: UUID, address_id: str | None,
    ) -> None:
        """Use the exact receipt and checkout address inside its transaction."""
        if not db.is_in_transaction():
            raise RuntimeError("Record delivery tracking with the confirmed checkout receipt.")
        if not encrypted_recipient or not address_id or await deletion_pending(db, sender):
            return
        if not await db.fetchval("SELECT to_regclass('delivery_tracking') IS NOT NULL"):
            return
        try:
            orders = await self._checkout.confirmed_order_ids(db, sender, generation, attempt_id=attempt_id)
            recipient = self._encryption.decrypt(encrypted_recipient).decode()
        except (CheckoutUnavailable, InvalidToken, UnicodeError):
            return
        for order in orders:
            try:
                await self._store.register(db, sender, recipient, generation, order_id=order, address_id=address_id)
            except ValueError:
                # A malformed identifier or inconsistent recipient cannot authorize a notice.
                continue

    async def process_due(self) -> None:
        if await self._pool.fetchval("SELECT to_regclass('delivery_tracking') IS NOT NULL"):
            await self._store.process_due(self._poll, self._send, notifications_enabled, ready=self._ready)

    @staticmethod
    async def _ready(db: asyncpg.Connection, sender: bytes) -> bool:
        if await deletion_pending(db, sender):
            await db.execute("DELETE FROM delivery_tracking WHERE sender_hash = $1", sender)
            return False
        # Leave an already verified opt-out or deletion request to the inbox worker first.
        return not await db.fetchval(
            """
            SELECT EXISTS (
                SELECT FROM shopping_inbox WHERE sender_hash = $1
                    AND processed_at IS NULL AND expires_at > clock_timestamp()
            )
            """,
            sender,
        )
