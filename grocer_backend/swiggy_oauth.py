"""Start a Swiggy OAuth request for a verified WhatsApp sender."""

import base64
import hashlib
import hmac
import secrets
from urllib.parse import urlencode

import asyncpg
import httpx
from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict, Field, ValidationError

AUTHORIZATION_URL = "https://mcp.swiggy.com/auth/authorize"
from grocer_backend.privacy import deletion_pending
from grocer_backend.whatsapp_delivery import queue_reply

TOKEN_URL = "https://mcp.swiggy.com/auth/token"
REDIRECT_URI = "https://grocerr.vercel.app/"


def _base64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


class SwiggyAuthorization:
    def __init__(self, client_id: str, secret: str) -> None:
        self._client_id = client_id
        self._key = secret.encode()

    def verifier(self, state: str) -> str:
        # A stable, secret keyed verifier can be reconstructed at callback time.
        return _base64url(hmac.digest(self._key, b"swiggy-pkce:" + state.encode(), "sha256"))

    async def prepare(
        self, connection: asyncpg.Connection, sender_hash: bytes, recipient: bytes | None = None
    ) -> str:
        state = secrets.token_urlsafe(32)
        challenge = _base64url(hashlib.sha256(self.verifier(state).encode()).digest())

        await connection.execute(
            """
            INSERT INTO swiggy_oauth_requests (sender_hash, state_hash, encrypted_recipient)
            VALUES ($1, $2, $3)
            ON CONFLICT (sender_hash) DO UPDATE
            SET state_hash = EXCLUDED.state_hash, expires_at = EXCLUDED.expires_at,
                claimed_at = NULL, encrypted_recipient = EXCLUDED.encrypted_recipient
            """,
            sender_hash,
            hashlib.sha256(state.encode()).digest(),
            recipient,
        )
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self._client_id,
                "redirect_uri": REDIRECT_URI,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "state": state,
                "scope": "mcp:tools",
            }
        )
        return f"{AUTHORIZATION_URL}?{query}"


class OAuthRequestUnavailable(Exception):
    """This sign-in request is no longer eligible to complete."""


class OAuthExchangeFailed(Exception):
    """Swiggy did not return a usable token set. Do not exchange this code again."""


class TokenResponse(BaseModel):
    model_config = ConfigDict(strict=True)

    access_token: str = Field(min_length=1, max_length=16384, repr=False)
    refresh_token: str = Field(min_length=1, max_length=16384, repr=False)
    token_type: str = Field(pattern=r"(?i)^bearer$")
    expires_in: int = Field(gt=0, le=2_147_483_647)


class StoredTokens(TokenResponse):
    cart_generation: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$", repr=False)

    @classmethod
    def from_provider(cls, tokens: TokenResponse, generation: str | None) -> "StoredTokens":
        return cls(**tokens.model_dump(exclude={"cart_generation"}), cart_generation=generation)


async def lock_shopper_connection(connection: asyncpg.Connection, sender_hash: bytes) -> None:
    # Acquire before OAuth or connection row locks. Both writers use the same order.
    key = int.from_bytes(sender_hash[:4], "big", signed=True)
    await connection.execute("SELECT pg_advisory_xact_lock(638541072, $1)", key)


class SwiggyCallback:
    def __init__(
        self,
        pool: asyncpg.Pool,
        authorization: SwiggyAuthorization,
        encryption: Fernet,
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        self._pool = pool
        self._authorization = authorization
        self._encryption = encryption
        self._transport = transport

    async def complete(self, state: str, code: str | None) -> None:
        state_hash = hashlib.sha256(state.encode()).digest()
        # Commit the claim before exchanging the single-use provider code.
        request = await self._pool.fetchrow(
            """
            UPDATE swiggy_oauth_requests SET claimed_at = clock_timestamp()
            WHERE state_hash = $1 AND expires_at > clock_timestamp() AND claimed_at IS NULL
            RETURNING sender_hash, encrypted_recipient
            """,
            state_hash,
        )
        if request is None:
            raise OAuthRequestUnavailable
        sender = request["sender_hash"]
        if code is None:
            return

        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=8.0, follow_redirects=False
            ) as client:
                response = await client.post(
                    TOKEN_URL,
                    json={
                        "grant_type": "authorization_code",
                        "code": code,
                        "code_verifier": self._authorization.verifier(state),
                        "redirect_uri": REDIRECT_URI,
                    },
                )
                response.raise_for_status()
                tokens = TokenResponse.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError):
            raise OAuthExchangeFailed from None

        stored = StoredTokens.from_provider(tokens, secrets.token_hex(16))
        encrypted = self._encryption.encrypt(stored.model_dump_json().encode())
        async with self._pool.acquire() as connection, connection.transaction():
            await lock_shopper_connection(connection, sender)
            # Serialize with a newer sign-in for the same sender. An older exchange
            # that finishes later must not overwrite the shopper's new connection.
            current = await connection.fetchval(
                """
                SELECT true FROM swiggy_oauth_requests
                WHERE sender_hash = $1 AND state_hash = $2 FOR UPDATE
                """,
                sender,
                state_hash,
            )
            if not current or await deletion_pending(connection, sender):
                raise OAuthRequestUnavailable
            await connection.execute(
                """
                INSERT INTO swiggy_connections (sender_hash, encrypted_tokens, access_expires_at)
                VALUES ($1, $2, clock_timestamp() + $3 * interval '1 second')
                ON CONFLICT (sender_hash) DO UPDATE
                SET encrypted_tokens = EXCLUDED.encrypted_tokens,
                    access_expires_at = EXCLUDED.access_expires_at
                """,
                sender,
                encrypted,
                tokens.expires_in,
            )
            if request["encrypted_recipient"] is not None:
                await queue_reply(
                    connection, request["encrypted_recipient"],
                    "Swiggy is connected.",
                    self._encryption,
                )
