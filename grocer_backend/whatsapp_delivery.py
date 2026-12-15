"""Deliver queued replies through WhatsApp Cloud API."""

import hmac
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

# Plain replies have always been UTF-8, so no text can start with this marker.
_ADDRESS_PROMPT_TAG = b"\xffaddress:"

ReplyOutcome = Callable[[asyncpg.Connection, bytes, int, datetime | None], Awaitable[None]]


@dataclass(frozen=True)
class AddressPrompt:
    text: str
    code: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    title: str
    purpose: Literal["address", "checkout", "cart"] = "address"


_ADDRESS_PROMPT = TypeAdapter(AddressPrompt)


class AcceptedMessage(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str = Field(min_length=1)


class AcceptedSend(BaseModel):
    model_config = ConfigDict(strict=True)
    messages: list[AcceptedMessage] = Field(min_length=1)


async def queue_reply(
    connection: asyncpg.Connection,
    recipient: bytes,
    message: str | AddressPrompt,
    encryption: Fernet,
) -> int:
    if isinstance(message, AddressPrompt):
        body = _ADDRESS_PROMPT_TAG + _ADDRESS_PROMPT.dump_json(message)
    else:
        body = message.encode()
    return await connection.fetchval(
        """
        INSERT INTO connect_outbound (encrypted_recipient, encrypted_body, expires_at)
        VALUES ($1, $2, clock_timestamp() + interval '2 minutes') RETURNING id
        """,
        recipient,
        encryption.encrypt(body),
    )


def _message_payload(body: bytes) -> dict[str, object]:
    if not body.startswith(_ADDRESS_PROMPT_TAG):
        return {"type": "text", "text": {"body": body.decode(), "preview_url": False}}

    prompt = _ADDRESS_PROMPT.validate_json(
        body[len(_ADDRESS_PROMPT_TAG) :], strict=True
    )
    return {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": prompt.text},
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": f"{prompt.purpose}:{prompt.code}",
                            "title": prompt.title,
                        },
                    }
                ],
            },
        },
    }


class WhatsAppDelivery:
    def __init__(
        self,
        pool: asyncpg.Pool,
        encryption: Fernet,
        phone_number_id: str,
        access_token: str,
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        self._pool = pool
        self._encryption = encryption
        self._url = f"https://graph.facebook.com/v25.0/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {access_token}"}
        self._transport = transport

    async def _send(self, client: httpx.AsyncClient, recipient: str, body: bytes) -> None:
        response = await client.post(
            self._url,
            headers=self._headers,
            json={
                "messaging_product": "whatsapp",
                "to": recipient,
                **_message_payload(body),
            },
        )
        response.raise_for_status()
        AcceptedSend.model_validate_json(response.content)

    async def send_once(self, recipient: str, text: str) -> None:
        """Send after the caller has committed a durable claim."""
        async with httpx.AsyncClient(
            transport=self._transport, timeout=5.0, follow_redirects=False,
        ) as client:
            await self._send(client, recipient, text.encode())

    async def _deliver_claimed(
        self, db: asyncpg.Connection, client: httpx.AsyncClient, row_id: int, recipient: str,
        sender: bytes, on_outcome: ReplyOutcome | None,
    ) -> Literal["sent", "unconfirmed"] | None:
        # Commit the claim before posting. A lost response or interrupted process
        # never gives a later worker permission to send the same reply again.
        encrypted = await db.fetchval(
            """
            UPDATE connect_outbound SET outcome = 'claimed'
            WHERE id = $1 AND outcome IS NULL AND expires_at > clock_timestamp()
            RETURNING encrypted_body
            """, row_id,
        )
        if encrypted is None:
            return None
        outcome: Literal["sent", "unconfirmed"]
        try:
            await self._send(client, recipient, self._encryption.decrypt(encrypted))
        except (httpx.HTTPError, ValidationError, InvalidToken, UnicodeError):
            outcome = "unconfirmed"
        else:
            outcome = "sent"
        async with db.transaction():
            finished_at = await db.fetchval(
                """
                UPDATE connect_outbound SET outcome = $2, expires_at = clock_timestamp()
                WHERE id = $1 RETURNING expires_at
                """, row_id, outcome,
            )
            if on_outcome is not None:
                await on_outcome(db, sender, row_id, finished_at if outcome == "sent" else None)
        return outcome

    async def deliver_pending(
        self, connect_secret: str, *, on_outcome: ReplyOutcome | None = None,
    ) -> dict[str, int]:
        result = {"sent": 0, "unconfirmed": 0}
        async with (
            self._pool.acquire() as db,
            httpx.AsyncClient(transport=self._transport, timeout=5.0, follow_redirects=False) as client,
        ):
            candidates = await db.fetch(
                """
                SELECT id, encrypted_recipient FROM connect_outbound
                WHERE outcome IS NULL AND expires_at > clock_timestamp()
                ORDER BY id LIMIT 16
                """,
            )
            for row in candidates:
                if result["sent"] + result["unconfirmed"] >= 2:
                    break
                try:
                    recipient = self._encryption.decrypt(row["encrypted_recipient"]).decode()
                except (InvalidToken, UnicodeError):
                    discarded = await db.fetchval(
                        """
                        UPDATE connect_outbound SET outcome = 'unconfirmed', expires_at = clock_timestamp()
                        WHERE id = $1 AND outcome IS NULL AND expires_at > clock_timestamp()
                        RETURNING true
                        """, row["id"],
                    )
                    result["unconfirmed"] += int(bool(discarded))
                    continue
                sender = hmac.digest(connect_secret.encode(), f"sender:{recipient}".encode(), "sha256")
                key = int.from_bytes(sender[:4], "big", signed=True)
                # Use the deletion worker's shopper lock before claiming. A job
                # that loses the lock leaves the reply available for a later wake.
                if not await db.fetchval("SELECT pg_try_advisory_lock(638541072, $1)", key):
                    continue
                try:
                    outcome = await self._deliver_claimed(db, client, row["id"], recipient, sender, on_outcome)
                    if outcome is not None:
                        result[outcome] += 1
                finally:
                    await db.execute("SELECT pg_advisory_unlock(638541072, $1)", key)
        return result
