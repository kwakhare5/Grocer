"""Deliver saved account-link messages through WhatsApp Cloud API."""

import asyncpg
import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class AcceptedMessage(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str = Field(min_length=1)


class AcceptedSend(BaseModel):
    model_config = ConfigDict(strict=True)
    messages: list[AcceptedMessage] = Field(min_length=1)


async def queue_reply(
    connection: asyncpg.Connection,
    recipient: bytes,
    message: str,
    encryption: Fernet,
) -> None:
    await connection.execute(
        """
        INSERT INTO connect_outbound (encrypted_recipient, encrypted_body, expires_at)
        VALUES ($1, $2, clock_timestamp() + interval '2 minutes')
        """,
        recipient,
        encryption.encrypt(message.encode()),
    )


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

    async def deliver_pending(self) -> dict[str, int]:
        result = {"sent": 0, "unconfirmed": 0}
        async with httpx.AsyncClient(
            transport=self._transport, timeout=5.0, follow_redirects=False
        ) as client:
            for _ in range(2):
                # Commit before posting. If the response is lost, Meta may still
                # have accepted it. A subsequent job cannot claim it again.
                row = await self._pool.fetchrow(
                    """
                    UPDATE connect_outbound SET outcome = 'claimed'
                    WHERE id = (
                        SELECT id FROM connect_outbound
                        WHERE outcome IS NULL AND expires_at > clock_timestamp()
                        ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
                    )
                    RETURNING id, encrypted_recipient, encrypted_body
                    """
                )
                if row is None:
                    break
                try:
                    recipient = self._encryption.decrypt(row["encrypted_recipient"]).decode()
                    body = self._encryption.decrypt(row["encrypted_body"]).decode()
                    response = await client.post(
                        self._url,
                        headers=self._headers,
                        json={
                            "messaging_product": "whatsapp",
                            "type": "text",
                            "to": recipient,
                            "text": {"body": body, "preview_url": False},
                        },
                    )
                    response.raise_for_status()
                    AcceptedSend.model_validate_json(response.content)
                except (httpx.HTTPError, ValidationError, InvalidToken, UnicodeError):
                    # Persist the uncertain result without keeping provider error details.
                    outcome = "unconfirmed"
                else:
                    outcome = "sent"
                await self._pool.execute(
                    """
                    UPDATE connect_outbound SET outcome = $2, expires_at = clock_timestamp()
                    WHERE id = $1
                    """,
                    row["id"],
                    outcome,
                )
                result[outcome] += 1
        return result
