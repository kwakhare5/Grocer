"""Phone ownership for the website-to-WhatsApp handoff."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode

import asyncpg
from cryptography.fernet import Fernet

from grocer_backend.swiggy_oauth import SwiggyAuthorization
from grocer_backend.whatsapp_delivery import queue_reply


@dataclass(frozen=True)
class ConnectAttempt:
    event_id: str
    sender: str
    code: str


class Connect:
    def __init__(
        self,
        pool: asyncpg.Pool,
        secret: str,
        swiggy_client_id: str = "",
        reply_encryption: Fernet | None = None,
    ) -> None:
        self._pool = pool
        self._reply_encryption = reply_encryption
        self._key = secret.encode()
        self._swiggy = (
            SwiggyAuthorization(swiggy_client_id, secret) if swiggy_client_id else None
        )

    def _digest(self, label: str, value: str) -> bytes:
        return hmac.digest(self._key, f"{label}:{value}".encode(), hashlib.sha256)

    async def start(self, phone: str, destination: str) -> str:
        code = secrets.token_urlsafe(24)
        await self._pool.execute(
            "INSERT INTO connect_challenges (code_hash, sender_hash) VALUES ($1, $2)",
            self._digest("code", code),
            self._digest("sender", phone.removeprefix("+")),
        )
        query = urlencode({"text": f"connect {code}"})
        return f"https://wa.me/{destination}?{query}"

    async def save(self, attempts: list[ConnectAttempt]) -> None:
        await self._pool.executemany(
            """
            INSERT INTO connect_inbox (event_id, sender_hash, code_hash, encrypted_recipient)
            VALUES ($1, $2, $3, $4) ON CONFLICT (event_id) DO NOTHING
            """,
            [
                (
                    attempt.event_id,
                    self._digest("sender", attempt.sender),
                    self._digest("code", attempt.code),
                    self._reply_encryption.encrypt(attempt.sender.encode())
                    if self._reply_encryption is not None else None,
                )
                for attempt in attempts
            ],
        )

    async def process_pending(self) -> dict[str, int | list[str]]:
        counts = {"verified": 0, "rejected": 0}
        sign_in_links: list[str] = []
        async with self._pool.acquire() as connection, connection.transaction():
            await connection.execute(
                "DELETE FROM connect_inbox WHERE received_at <= now() - interval '24 hours'"
            )
            await connection.execute(
                "DELETE FROM connect_challenges WHERE expires_at <= now() - interval '24 hours'"
            )
            await connection.execute("DELETE FROM swiggy_oauth_requests WHERE expires_at <= now()")
            await connection.execute("DELETE FROM connect_outbound WHERE expires_at <= now()")
            # Expire cart comparison material independently of the cart feature flags.
            if await connection.fetchval("SELECT to_regclass('shopping_cart_claim') IS NOT NULL"):
                await connection.execute(
                    """
                    UPDATE shopping_cart_claim SET target_digest = NULL, target_expires_at = NULL
                    WHERE target_expires_at <= clock_timestamp()
                    """
                )
            if await connection.fetchval("SELECT to_regclass('shopping_address_claim') IS NOT NULL"):
                await connection.execute(
                    """
                    UPDATE shopping_address_claim
                    SET operation = NULL, generation_digest = NULL, target_digest = NULL, line_digest = NULL,
                        prior_matches_digest = NULL, expires_at = NULL
                    WHERE expires_at <= clock_timestamp()
                    """
                )
            inbox = await connection.fetch(
                """
                SELECT event_id, sender_hash, code_hash, received_at, encrypted_recipient
                FROM connect_inbox
                WHERE outcome IS NULL
                ORDER BY received_at, event_id LIMIT 50 FOR UPDATE SKIP LOCKED
                """
            )
            for event in inbox:
                redeemed = await connection.fetchval(
                    """
                    UPDATE connect_challenges SET verified_at = now()
                    WHERE code_hash = $1 AND sender_hash = $2
                      AND expires_at > $3 AND verified_at IS NULL
                    RETURNING true
                    """,
                    event["code_hash"],
                    event["sender_hash"],
                    event["received_at"],
                )
                outcome = "verified" if redeemed else "rejected"
                await connection.execute(
                    "UPDATE connect_inbox SET outcome = $2, encrypted_recipient = NULL "
                    "WHERE event_id = $1",
                    event["event_id"],
                    outcome,
                )
                counts[outcome] += 1
                if redeemed and self._swiggy is not None:
                    recipient = event["encrypted_recipient"]
                    if self._reply_encryption is None:
                        sign_in_links.append(
                            await self._swiggy.prepare(connection, event["sender_hash"])
                        )
                    elif recipient is not None:
                        link = await self._swiggy.prepare(connection, event["sender_hash"], recipient)
                        await queue_reply(
                            connection, recipient, f"Connect your Swiggy account: {link}",
                            self._reply_encryption,
                        )
        result: dict[str, int | list[str]] = {**counts}
        if sign_in_links:
            result["sign_in_links"] = sign_in_links
        return result
