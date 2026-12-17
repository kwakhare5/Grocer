import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Protocol
from urllib.parse import urlencode
from uuid import UUID

import asyncpg
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, StrictStr


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phone_number: StrictStr


class OAuthProviderError(Exception):
    pass


class OAuthProvider(Protocol):
    async def exchange(self, code: str, verifier: str) -> dict[str, object]: ...


class ConfirmationUncertain(Exception):
    pass


class StaleConsentClaim(Exception):
    pass


class ConfirmationOutbound(Protocol):
    async def send_confirmation(self, sender: str, button_id: str, text: str) -> str: ...


class ConnectService:
    def __init__(
        self,
        database_url: str,
        whatsapp_number: str,
        *,
        oauth_client_id: str = "",
        token_key: bytes | None = None,
        provider: OAuthProvider | None = None,
        consent_outbound: ConfirmationOutbound | None = None,
        pending_key: bytes | None = None,
    ) -> None:
        if not re.fullmatch(r"[1-9][0-9]{7,14}", whatsapp_number):
            raise ValueError("Invalid WhatsApp destination")
        self.database_url = database_url
        self.whatsapp_number = whatsapp_number
        self.oauth_client_id = oauth_client_id
        self.cipher = Fernet(token_key) if token_key else None
        self.sender_key = (
            hmac.digest(token_key, b"grocer-connect-sender-v1", "sha256") if token_key else None
        )
        self.provider = provider
        self.consent_outbound = consent_outbound
        if pending_key is not None and len(pending_key) < 32:
            raise ValueError("pending_key must be at least 32 bytes")
        self.pending_key = pending_key

    async def start(self, phone_number: str) -> str:
        if not re.fullmatch(r"\+91[6-9][0-9]{9}", phone_number):
            raise ValueError("Invalid phone number")
        if not self.sender_key or not self.provider or not self.oauth_client_id:
            raise RuntimeError("Connect is not configured")
        token = secrets.token_urlsafe(32)
        connection = await asyncpg.connect(self.database_url)
        try:
            await connection.execute(
                """INSERT INTO grocer_connect.handoffs (token_hash, sender_hash, expires_at)
                   VALUES ($1, $2, now() + interval '10 minutes')""",
                hashlib.sha256(token.encode()).digest(),
                hmac.digest(self.sender_key, phone_number[1:].encode(), "sha256"),
            )
        finally:
            await connection.close()
        return f"https://wa.me/{self.whatsapp_number}?" + urlencode({"text": f"connect {token}"})

    async def begin_oauth(self, token: str, sender: str) -> str | None:
        if not self.cipher or not self.sender_key or not self.provider or not self.oauth_client_id:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token) or not re.fullmatch(
            r"91[6-9][0-9]{9}", sender
        ):
            return None
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).rstrip(b"=").decode()
        connection = await asyncpg.connect(self.database_url)
        try:
            async with connection.transaction():
                matched = await connection.fetchval(
                    """DELETE FROM grocer_connect.handoffs
                       WHERE token_hash = $1 AND sender_hash = $2 AND expires_at > now()
                       RETURNING true""",
                    hashlib.sha256(token.encode()).digest(),
                    hmac.digest(self.sender_key, sender.encode(), "sha256"),
                )
                if not matched:
                    return None
                await connection.execute(
                    """INSERT INTO grocer_connect.oauth_states
                       (state_hash, sender_hash, encrypted_verifier, expires_at)
                       VALUES ($1, $2, $3, now() + interval '10 minutes')""",
                    hashlib.sha256(state.encode()).digest(),
                    hmac.digest(self.sender_key, sender.encode(), "sha256"),
                    self.cipher.encrypt(verifier.encode()),
                )
                if self.consent_outbound:
                    await connection.execute(
                        "UPDATE grocer_connect.oauth_states SET encrypted_sender = $2 WHERE state_hash = $1",
                        hashlib.sha256(state.encode()).digest(), self.cipher.encrypt(sender.encode()),
                    )
        finally:
            await connection.close()
        query = urlencode({
            "response_type": "code",
            "client_id": self.oauth_client_id,
            "redirect_uri": "https://grocerr.vercel.app/",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
            "scope": "mcp:tools",
        })
        return f"https://mcp.swiggy.com/auth/authorize?{query}"

    async def complete_oauth(self, state: str, code: str) -> bool:
        if not self.cipher or not self.provider or not self.oauth_client_id or not self.sender_key:
            return False
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state) or not code or len(code) > 4096:
            return False
        connection = await asyncpg.connect(self.database_url)
        try:
            if not self.consent_outbound:
                await connection.execute(
                    "DELETE FROM grocer_connect.oauth_states WHERE state_hash = $1",
                    hashlib.sha256(state.encode()).digest(),
                )
                return False
            row = await connection.fetchrow(
                """DELETE FROM grocer_connect.oauth_states WHERE state_hash = $1
                   AND expires_at > now() RETURNING sender_hash, encrypted_verifier, encrypted_sender""",
                hashlib.sha256(state.encode()).digest(),
            )
            if not row or not row["encrypted_sender"]:
                return False
            try:
                verifier = self.cipher.decrypt(row["encrypted_verifier"]).decode()
                sender = self.cipher.decrypt(row["encrypted_sender"]).decode()
                if not hmac.compare_digest(
                    hmac.digest(self.sender_key, sender.encode(), "sha256"), row["sender_hash"]
                ):
                    return False
                exchange_started = int(time.time())
                result = await self.provider.exchange(code, verifier)
            except (InvalidToken, UnicodeError, OAuthProviderError):
                return False
            if (
                not isinstance(result, dict)
                or not isinstance(result.get("access_token"), str) or not result["access_token"]
                or not isinstance(result.get("refresh_token"), str) or not result["refresh_token"]
                or not isinstance(result.get("token_type"), str)
                or result["token_type"].lower() != "bearer"
                or type(result.get("expires_in")) is not int or result["expires_in"] <= 0
            ):
                return False
            token = secrets.token_urlsafe(32)
            consent_hash = hashlib.sha256(token.encode()).digest()
            tokens = {key: result[key] for key in ("access_token", "refresh_token", "token_type")}
            tokens["expires_at"] = exchange_started + result["expires_in"]
            inserted = await connection.fetchval(
                """INSERT INTO grocer_connect.oauth_consents
                   (consent_hash, sender_hash, encrypted_tokens, state, expires_at)
                   VALUES ($1, $2, $3, 'sending', now() + interval '10 minutes')
                   ON CONFLICT (sender_hash) DO NOTHING RETURNING true""",
                consent_hash, row["sender_hash"], self.cipher.encrypt(json.dumps(tokens).encode()),
            )
            if not inserted:
                return False
            try:
                message_id = await self.consent_outbound.send_confirmation(
                    sender, "oauth_confirm:" + token,
                    "Only confirm if you connected your own Swiggy account. "
                    "We cannot verify which account was authorized. Do not confirm if unsure.",
                )
            except ConfirmationUncertain:
                await connection.execute(
                    "UPDATE grocer_connect.oauth_consents SET state = 'uncertain' WHERE consent_hash = $1",
                    consent_hash,
                )
                return False
            if not isinstance(message_id, str) or not message_id:
                return False
            sent = await connection.fetchval(
                """UPDATE grocer_connect.oauth_consents SET state = 'sent', message_id = $2
                   WHERE consent_hash = $1 AND state = 'sending' AND expires_at > now()
                   RETURNING true""",
                consent_hash, message_id,
            )
            return sent is True
        finally:
            await connection.close()

    async def confirm_oauth(
        self, sender: str, payload: dict, event_id: str, claim_token: UUID
    ) -> bool:
        if not self.consent_outbound or not self.sender_key:
            return False
        interactive = payload.get("interactive")
        context = payload.get("context")
        if not isinstance(interactive, dict) or interactive.get("type") != "button_reply":
            return False
        reply = interactive.get("button_reply")
        button = reply.get("id") if isinstance(reply, dict) else None
        message_id = context.get("id") if isinstance(context, dict) else None
        if not isinstance(button, str) or not re.fullmatch(r"oauth_confirm:[A-Za-z0-9_-]{43}", button):
            return False
        if not isinstance(message_id, str) or not re.fullmatch(r"91[6-9][0-9]{9}", sender):
            return False
        connection = await asyncpg.connect(self.database_url)
        try:
            async with connection.transaction():
                claim = await connection.fetchrow(
                    """SELECT lease_until, created_at FROM intake_work
                       WHERE event_id = $1 AND shopper_id = $2 AND state = 'claimed'
                         AND claim_token = $3 AND payload = $4::jsonb FOR UPDATE""",
                    event_id, sender, claim_token, json.dumps(payload),
                )
                if not claim or not await connection.fetchval(
                    "SELECT $1::timestamptz > clock_timestamp() "
                    "AND $2::timestamptz + interval '24 hours' > clock_timestamp()",
                    claim["lease_until"], claim["created_at"],
                ):
                    return False
                if self.pending_key:
                    shopper_hash = hmac.digest(
                        self.pending_key, b"pending-shopper" + bytes([0]) + sender.encode(), "sha256"
                    )
                    await connection.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(encode($1::bytea, 'hex'), 0))",
                        shopper_hash,
                    )
                if not await connection.fetchval(
                    "SELECT $1::timestamptz > clock_timestamp() "
                    "AND $2::timestamptz + interval '24 hours' > clock_timestamp()",
                    claim["lease_until"], claim["created_at"],
                ):
                    raise StaleConsentClaim
                row = await connection.fetchrow(
                    """DELETE FROM grocer_connect.oauth_consents
                       WHERE consent_hash = $1 AND sender_hash = $2 AND message_id = $3
                         AND state = 'sent' AND expires_at > clock_timestamp()
                       RETURNING sender_hash, encrypted_tokens""",
                    hashlib.sha256(button.removeprefix("oauth_confirm:").encode()).digest(),
                    hmac.digest(self.sender_key, sender.encode(), "sha256"), message_id,
                )
                if not row:
                    return False
                if not await connection.fetchval(
                    "SELECT $1::timestamptz > clock_timestamp() "
                    "AND $2::timestamptz + interval '24 hours' > clock_timestamp()",
                    claim["lease_until"], claim["created_at"],
                ):
                    raise StaleConsentClaim
                await connection.execute(
                    """INSERT INTO grocer_connect.credentials (sender_hash, encrypted_tokens)
                       VALUES ($1, $2) ON CONFLICT (sender_hash) DO UPDATE
                       SET encrypted_tokens = EXCLUDED.encrypted_tokens, updated_at = now()""",
                    row["sender_hash"], row["encrypted_tokens"],
                )
                if self.pending_key:
                    await connection.execute(
                        """UPDATE pending_requests SET handoff_state = 'ready'
                           WHERE shopper_hash = $1 AND handoff_state = 'waiting' AND expires_at > clock_timestamp()""",
                        shopper_hash,
                    )
                if not await connection.fetchval(
                    "SELECT $1::timestamptz > clock_timestamp() "
                    "AND $2::timestamptz + interval '24 hours' > clock_timestamp()",
                    claim["lease_until"], claim["created_at"],
                ):
                    raise StaleConsentClaim
                return True
        except StaleConsentClaim:
            return False
        finally:
            await connection.close()

    async def purge_expired(self) -> None:
        connection = await asyncpg.connect(self.database_url)
        try:
            async with connection.transaction():
                await connection.execute(
                    "DELETE FROM grocer_connect.handoffs WHERE expires_at <= now()"
                )
                await connection.execute(
                    "DELETE FROM grocer_connect.oauth_states WHERE expires_at <= now()"
                )
                if await connection.fetchval("SELECT to_regclass('grocer_connect.oauth_consents') IS NOT NULL"):
                    await connection.execute(
                        "DELETE FROM grocer_connect.oauth_consents WHERE expires_at <= now()"
                    )
        finally:
            await connection.close()


def create_connect_router(service: ConnectService) -> APIRouter:
    router = APIRouter()

    @router.post("/api/connect/start")
    async def start(body: StartRequest, response: Response) -> dict[str, str]:
        try:
            url = await service.start(body.phone_number)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Invalid phone number") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail="Connect is unavailable") from exc
        response.headers["Cache-Control"] = "no-store"
        return {"whatsapp_url": url}

    return router
