"""Resume due checkout settlement under the same lock as the signed inbox worker."""

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import ValidationError

from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.checkout_flow import CheckoutFlow, CheckoutNotice
from grocer_backend.checkout_provider import SwiggyCheckout
from grocer_backend.whatsapp_delivery import queue_reply

OpenProvider = Callable[
    [asyncpg.Connection, bytes],
    AbstractAsyncContextManager[tuple[str, SwiggyCheckout] | None],
]
RegisterConfirmed = Callable[[asyncpg.Connection, str, CheckoutNotice], Awaitable[None]]

_SHOPPER_LOCK = 638541072
_BATCH_SIZE = 4


class CheckoutRecovery:
    def __init__(self, pool: asyncpg.Pool, flow: CheckoutFlow, encryption: Fernet) -> None:
        self._pool = pool
        self._flow = flow
        self._encryption = encryption

    async def process_due(
        self,
        open_provider: OpenProvider,
        *,
        allowed_sender_hash: bytes | None = None,
        on_confirmed: RegisterConfirmed | None = None,
    ) -> None:
        """Queue replies under the attempt transaction, and drain the outbox separately."""
        async with self._pool.acquire() as db:
            installed = await db.fetchval(
                """
                SELECT to_regclass('shopping_checkout_approval') IS NOT NULL
                   AND to_regclass('shopping_checkout_attempt') IS NOT NULL
                   AND to_regclass('shopping_checkout_receipt') IS NOT NULL
                """
            )
            if not installed:
                return
            await self._flow.expire(db)
            if not self._flow.execution_enabled:
                return

            for sender_hash in await self._flow.due_shoppers(
                db, limit=_BATCH_SIZE, allowed_sender_hash=allowed_sender_hash,
            ):
                lock_key = int.from_bytes(sender_hash[:4], "big", signed=True)
                locked = await db.fetchval("SELECT pg_try_advisory_lock($1, $2)", _SHOPPER_LOCK, lock_key)
                if not locked:
                    continue
                try:
                    await self._process_shopper(db, sender_hash, open_provider, on_confirmed)
                finally:
                    await db.execute("SELECT pg_advisory_unlock($1, $2)", _SHOPPER_LOCK, lock_key)

    async def _process_shopper(
        self, db: asyncpg.Connection, sender_hash: bytes, open_provider: OpenProvider,
        on_confirmed: RegisterConfirmed | None,
    ) -> None:
        if sender_hash not in await self._flow.due_shoppers(db, limit=1, allowed_sender_hash=sender_hash):
            return
        try:
            async with open_provider(db, sender_hash) as active:
                if active is None:
                    await self._flow.defer_unavailable(db, sender_hash)
                    return
                generation, provider = active

                async def notify(connection: asyncpg.Connection, notice: CheckoutNotice) -> None:
                    if notice.encrypted_recipient is not None:
                        await queue_reply(connection, notice.encrypted_recipient, notice.text, self._encryption)
                        if on_confirmed is not None and notice.order_ids:
                            await on_confirmed(connection, generation, notice)

                await self._flow.reconcile(db, sender_hash, generation, provider, notify=notify)
        except httpx.HTTPError as error:
            await self._flow.defer_unavailable(db, sender_hash, error=error)
        except (CheckoutUnavailable, InvalidToken, ValidationError):
            await self._flow.defer_unavailable(db, sender_hash)
