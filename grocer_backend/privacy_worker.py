"""Run shopper privacy replies and resume pending erasure without changing inbox ownership."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import JsonValue, ValidationError

from grocer_backend.address_management import SavedAddressesUnavailable
from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.checkout_flow import CheckoutFlow
from grocer_backend.delivery_worker import RefreshSwiggy, SwiggyToolCall
from grocer_backend.privacy import (
    DeliveryCheck,
    check_active_deliveries,
    due_deletions,
    privacy_reply,
    reconcile_pending_deletion,
)
from grocer_backend.swiggy_oauth import StoredTokens
from grocer_backend.whatsapp_delivery import AddressPrompt

ConnectionGeneration = Callable[[asyncpg.Connection, bytes], Awaitable[str | None]]


class PrivacyWorker:
    def __init__(
        self, pool: asyncpg.Pool, encryption: Fernet, transport: httpx.AsyncBaseTransport | None,
        checkout: CheckoutFlow, *, call: SwiggyToolCall, refresh: RefreshSwiggy,
        generation: ConnectionGeneration, reconnect: type[Exception],
    ) -> None:
        self._pool = pool
        self._encryption = encryption
        self._transport = transport
        self._checkout = checkout
        self._call = call
        self._refresh = refresh
        self._generation = generation
        self._reconnect = reconnect

    async def reply(
        self, db: asyncpg.Connection, sender: bytes, row: asyncpg.Record,
        body: str, button: str | None, *, recipient: bytes,
    ) -> str | AddressPrompt | None:
        """Handle a privacy command inside the caller's existing inbox transaction."""
        receipts = ()
        verified = True
        if button:
            try:
                receipts = await self._confirmed_receipts(db, sender)
            except (CheckoutUnavailable, InvalidToken, ValidationError):
                verified = False

        async def delivery_probe(known: tuple[str, ...]) -> DeliveryCheck:
            if not verified:
                return DeliveryCheck(known, False)
            return await self._check_delivery(db, sender, row, known)

        return await privacy_reply(
            db, sender, body, button, self._encryption, recipient=recipient,
            check_delivery=delivery_probe, confirmed_order_ids=receipts,
        )

    async def _confirmed_receipts(self, db: asyncpg.Connection, sender: bytes) -> tuple[str, ...]:
        if not await db.fetchval("SELECT to_regclass('shopping_checkout_receipt') IS NOT NULL"):
            return ()
        if not await db.fetchval(
            """
            SELECT EXISTS (SELECT 1 FROM shopping_checkout_receipt
            WHERE sender_hash = $1 AND expires_at > clock_timestamp())
            """, sender,
        ):
            return ()
        generation = await self._generation(db, sender)
        if generation is None:
            raise CheckoutUnavailable("Cannot verify the checkout receipt connection.")
        return await self._checkout.confirmed_order_ids(db, sender, generation)

    async def _check_delivery(
        self, db: asyncpg.Connection, sender: bytes, row: asyncpg.Record, known: tuple[str, ...],
    ) -> DeliveryCheck:
        try:
            tokens = StoredTokens.model_validate_json(self._encryption.decrypt(row["encrypted_tokens"]))
            async with httpx.AsyncClient(transport=self._transport, timeout=5, follow_redirects=False) as client:
                refreshed = row["access_expires_at"] <= datetime.now(UTC)
                if refreshed:
                    tokens = await self._refresh(client, db, sender, tokens)

                async def call(name: str, arguments: dict[str, JsonValue]) -> JsonValue:
                    nonlocal refreshed, tokens
                    try:
                        return await self._call(client, tokens.access_token, name, arguments)
                    except self._reconnect:
                        if refreshed:
                            raise
                        refreshed = True
                        tokens = await self._refresh(client, db, sender, tokens)
                        return await self._call(client, tokens.access_token, name, arguments)

                return await check_active_deliveries(
                    call, known, unavailable=(SavedAddressesUnavailable, self._reconnect),
                )
        except (httpx.HTTPError, ValidationError, InvalidToken, self._reconnect, SavedAddressesUnavailable):
            return DeliveryCheck(known, False)

    async def recover_deletions(self, *, shopper: bytes | None) -> None:
        async with self._pool.acquire() as db:
            for sender in await due_deletions(db, shopper=shopper):
                # The inbox and OAuth worker use this same shopper lock.
                key = int.from_bytes(sender[:4], "big", signed=True)
                if not await db.fetchval("SELECT pg_try_advisory_lock(638541072, $1)", key):
                    continue
                try:
                    row = await db.fetchrow(
                        "SELECT encrypted_tokens, access_expires_at FROM swiggy_connections WHERE sender_hash = $1",
                        sender,
                    )
                    if row is None:
                        continue
                    receipts: tuple[str, ...] = ()
                    verified = True
                    try:
                        receipts = await self._confirmed_receipts(db, sender)
                    except (CheckoutUnavailable, InvalidToken, ValidationError):
                        verified = False

                    async def probe(
                        known: tuple[str, ...],
                        verified: bool = verified,
                        sender: bytes = sender,
                        row: asyncpg.Record = row,
                    ) -> DeliveryCheck:
                        if not verified:
                            return DeliveryCheck(known, False)
                        return await self._check_delivery(db, sender, row, known)

                    await reconcile_pending_deletion(
                        db, sender, self._encryption, probe, confirmed_order_ids=receipts,
                    )
                finally:
                    await db.execute("SELECT pg_advisory_unlock(638541072, $1)", key)
