import base64
import hashlib
import hmac
import json
import re
import secrets
from typing import Protocol
from urllib.parse import urlencode

import asyncpg
from cryptography.fernet import Fernet, InvalidToken

from app.connect import ConnectService
from app.queue import Claim, WorkQueue


class OutboundUncertain(Exception):
    pass


class Outbound(Protocol):
    async def send(self, sender: str, text: str) -> None: ...

    async def send_confirmation(self, sender: str, button_id: str, text: str) -> str: ...


class ConnectWorker:
    def __init__(
        self,
        queue: WorkQueue,
        pool: asyncpg.Pool,
        effect_key: bytes,
        connect: ConnectService,
        outbound: Outbound,
    ) -> None:
        if len(effect_key) < 32:
            raise ValueError("effect_key must be at least 32 bytes")
        self._queue = queue
        self._pool = pool
        self._effect_key = effect_key
        key = hmac.digest(effect_key, b"grocer-worker-url-v1", "sha256")
        self._cipher = Fernet(base64.urlsafe_b64encode(key))
        self._connect = connect
        self._outbound = outbound

    async def _transition(
        self, claim: Claim, event_hash: bytes, old: str, new: str, encrypted_url: bytes | None = None
    ) -> bool:
        async with self._pool.acquire() as connection, connection.transaction():
            current = await connection.fetchval(
                """SELECT true FROM intake_work WHERE event_id = $1 AND state = 'claimed'
                   AND claim_token = $2 AND lease_until > now() FOR UPDATE""",
                claim.event_id, claim.token,
            )
            if not current:
                return False
            changed = await connection.fetchval(
                """UPDATE connect_outbound_effects SET state = $3, encrypted_url = $4,
                   updated_at = now() WHERE event_hash = $1 AND state = $2
                   AND ($2 <> 'ready' OR $3 <> 'sending'
                        OR created_at > now() - interval '10 minutes')
                   RETURNING true""",
                event_hash, old, new, encrypted_url,
            )
            return changed is True

    async def _prepare(self, claim: Claim, event_hash: bytes) -> tuple[str, str | None]:
        text = claim.payload.get("text")
        body = text.get("body") if isinstance(text, dict) else None
        match = (
            re.fullmatch(r"connect ([A-Za-z0-9_-]{43})", body)
            if isinstance(body, str) else None
        )
        connect = self._connect
        async with self._pool.acquire() as connection, connection.transaction():
            current = await connection.fetchval(
                """SELECT true FROM intake_work WHERE event_id = $1 AND state = 'claimed'
                   AND claim_token = $2 AND lease_until > now() FOR UPDATE""",
                claim.event_id, claim.token,
            )
            if not current:
                return "uncertain", None
            phase = await connection.fetchval(
                "SELECT state FROM connect_outbound_effects WHERE event_hash = $1 FOR UPDATE",
                event_hash,
            )
            if phase != "reserved":
                return "uncertain", None
            if (
                not connect.cipher or not connect.sender_key or not connect.provider
                or not connect.oauth_client_id
            ):
                return "uncertain", None
            if (
                isinstance(body, str) and body and not body.startswith("connect ")
                and re.fullmatch(r"91[6-9][0-9]{9}", claim.shopper_id)
            ):
                request = json.dumps({
                    "event_id": claim.event_id, "shopper_id": claim.shopper_id,
                    "payload": claim.payload,
                }).encode()
                shopper_hash = hmac.digest(
                    self._effect_key, b"pending-shopper\0" + claim.shopper_id.encode(), "sha256"
                )
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(encode($1::bytea, 'hex'), 0))",
                    shopper_hash,
                )
                connected = await connection.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.credentials WHERE sender_hash = $1)",
                    hmac.digest(connect.sender_key, claim.shopper_id.encode(), "sha256"),
                )
                await connection.execute(
                    """INSERT INTO pending_requests
                       (event_hash, shopper_hash, encrypted_request, created_at, expires_at, handoff_state, intake_sequence)
                       SELECT $1, $2, $3, created_at, created_at + interval '24 hours', $5, sequence_id
                       FROM intake_work WHERE event_id = $4
                       ON CONFLICT (event_hash) DO NOTHING""",
                    event_hash, shopper_hash, self._cipher.encrypt(request), claim.event_id,
                    "ready" if connected else "waiting",
                )
                reply = "Received. Your request is saved temporarily; automatic resumption is not available yet."
                if not connected:
                    reply += " Please connect your Swiggy account first."
                await connection.execute(
                    """UPDATE connect_outbound_effects SET state = 'ready', encrypted_url = $2,
                       updated_at = now() WHERE event_hash = $1""",
                    event_hash, self._cipher.encrypt(reply.encode()),
                )
                return "ready", reply
            if (
                match is None or not re.fullmatch(r"91[6-9][0-9]{9}", claim.shopper_id)
            ):
                matched = False
            else:
                sender_hash = hmac.digest(connect.sender_key, claim.shopper_id.encode(), "sha256")
                matched = await connection.fetchval(
                    """DELETE FROM grocer_connect.handoffs
                       WHERE token_hash = $1 AND sender_hash = $2 AND expires_at > now()
                       RETURNING true""",
                    hashlib.sha256(match.group(1).encode()).digest(), sender_hash,
                )
            if not matched:
                await connection.execute(
                    """UPDATE connect_outbound_effects SET state = 'rejected', updated_at = now()
                       WHERE event_hash = $1""",
                    event_hash,
                )
                return "rejected", None
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(32)
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()
            ).rstrip(b"=").decode()
            query = urlencode({
                "response_type": "code", "client_id": connect.oauth_client_id,
                "redirect_uri": "https://grocerr.vercel.app/", "code_challenge": challenge,
                "code_challenge_method": "S256", "state": state, "scope": "mcp:tools",
            })
            url = f"https://mcp.swiggy.com/auth/authorize?{query}"
            await connection.execute(
                """INSERT INTO grocer_connect.oauth_states
                   (state_hash, sender_hash, encrypted_verifier, expires_at)
                   VALUES ($1, $2, $3, now() + interval '10 minutes')""",
                hashlib.sha256(state.encode()).digest(), sender_hash,
                connect.cipher.encrypt(verifier.encode()),
            )
            if connect.consent_outbound:
                await connection.execute(
                    "UPDATE grocer_connect.oauth_states SET encrypted_sender = $2 WHERE state_hash = $1",
                    hashlib.sha256(state.encode()).digest(), connect.cipher.encrypt(claim.shopper_id.encode()),
                )
            await connection.execute(
                """UPDATE connect_outbound_effects SET state = 'ready', encrypted_url = $2,
                   updated_at = now() WHERE event_hash = $1""",
                event_hash, self._cipher.encrypt(url.encode()),
            )
            return "ready", url

    async def process_once(self) -> str:
        claim = await self._queue.claim()
        if claim is None:
            return "idle"
        if claim.payload.get("type") == "interactive":
            confirmed = await self._connect.confirm_oauth(
                claim.shopper_id, claim.payload, claim.event_id, claim.token
            )
            await self._queue.complete(claim)
            return "confirmed" if confirmed else "rejected"
        event_hash = hmac.digest(self._effect_key, claim.event_id.encode(), hashlib.sha256)
        async with self._pool.acquire() as connection:
            await connection.fetchval(
                """
                INSERT INTO connect_outbound_effects (event_hash, state)
                SELECT $1, 'reserved'
                FROM intake_work
                WHERE event_id = $2 AND state = 'claimed'
                  AND claim_token = $3 AND lease_until > now()
                ON CONFLICT (event_hash) DO NOTHING
                RETURNING true
                """,
                event_hash, claim.event_id, claim.token,
            )
            row = await connection.fetchrow(
                """SELECT state, encrypted_url,
                   created_at > now() - interval '10 minutes' AS fresh
                   FROM connect_outbound_effects WHERE event_hash = $1""",
                event_hash,
            )
        if row is None:
            return "uncertain"
        state = row["state"]
        if state in ("sent", "rejected"):
            await self._queue.complete(claim)
            return state
        if state == "reserved":
            state, url = await self._prepare(claim, event_hash)
            if state == "rejected":
                await self._queue.complete(claim)
                return "rejected"
            if state != "ready" or url is None:
                return "uncertain"
        elif state == "ready":
            if not row["fresh"]:
                if not await self._transition(claim, event_hash, "ready", "rejected"):
                    return "uncertain"
                await self._queue.complete(claim)
                return "rejected"
            try:
                url = self._cipher.decrypt(row["encrypted_url"]).decode()
            except (InvalidToken, UnicodeError, TypeError):
                return "uncertain"
        else:
            return "uncertain"
        if not await self._transition(claim, event_hash, "ready", "sending"):
            return "uncertain"
        try:
            await self._outbound.send(claim.shopper_id, url)
        except OutboundUncertain:
            state = "uncertain"
        else:
            state = "sent"
        async with self._pool.acquire() as connection:
            await connection.execute(
                "UPDATE connect_outbound_effects SET state = $2, updated_at = now() "
                "WHERE event_hash = $1 AND state = 'sending'",
                event_hash, state,
            )
        if state != "uncertain":
            await self._queue.complete(claim)
        return state

    async def purge_expired(self) -> None:
        async with self._pool.acquire() as connection:
            await connection.execute("DELETE FROM pending_requests WHERE expires_at <= now()")
            await connection.execute(
                """UPDATE connect_outbound_effects SET state = 'rejected',
                   encrypted_url = NULL, updated_at = now()
                   WHERE state = 'ready' AND created_at <= now() - interval '10 minutes'"""
            )
