"""Accept signed QStash wake-ups without trusting them to authorize provider writes."""

import base64
import binascii
import hashlib
import hmac
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError

RECOVERY_PATH = "/internal/recovery/wake"
_MAX_SIGNATURE_LENGTH = 4096
_MAX_BODY_LENGTH = 256
_RECOVERY_BODIES = {b"", b'{"action":"recover"}'}
_BASE64URL = re.compile(rb"[a-zA-Z0-9_-]+")


class _Header(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    alg: Literal["HS256"]
    typ: Literal["JWT"] | None = None


class _Claims(BaseModel):
    model_config = ConfigDict(strict=True)

    iss: Literal["Upstash"]
    sub: str
    nbf: int
    exp: int
    iat: int
    jti: str
    body: str


def _decode_segment(segment: bytes) -> bytes:
    if _BASE64URL.fullmatch(segment) is None:
        raise ValueError("Invalid base64url segment.")
    decoded = base64.b64decode(segment + b"=" * (-len(segment) % 4), altchars=b"-_", validate=True)
    if base64.urlsafe_b64encode(decoded).rstrip(b"=") != segment:
        raise ValueError("Noncanonical base64url segment.")
    return decoded


@dataclass(frozen=True, slots=True)
class QStashRecovery:
    destination: str
    current_signing_key: str = field(repr=False)
    next_signing_key: str = field(repr=False)

    def __post_init__(self) -> None:
        url = urlsplit(self.destination)
        if (
            url.scheme != "https"
            or not url.hostname
            or url.path != RECOVERY_PATH
            or url.query
            or url.fragment
            or url.username is not None
            or not all(key.strip() for key in (self.current_signing_key, self.next_signing_key))
        ):
            raise ValueError("Configure the HTTPS recovery URL and both QStash signing keys.")

    def verifies(self, signature: str, body: bytes) -> bool:
        if not signature or len(signature) > _MAX_SIGNATURE_LENGTH:
            return False
        try:
            header, payload, supplied = signature.encode("ascii").split(b".")
            received = _decode_segment(supplied)
            if len(received) != hashlib.sha256().digest_size:
                return False
            signed = header + b"." + payload
            matches = [
                hmac.compare_digest(received, hmac.digest(key.encode(), signed, "sha256"))
                for key in (self.current_signing_key, self.next_signing_key)
            ]
            if not any(matches):
                return False
            _Header.model_validate_json(_decode_segment(header))
            claims = _Claims.model_validate_json(_decode_segment(payload))
            body_digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest())
            claimed_digest = claims.body.encode("ascii")
            now = int(time.time())
            return (
                claims.sub == self.destination
                and claims.nbf <= now < claims.exp
                and claims.iat <= now
                and bool(claims.jti)
                and (
                    hmac.compare_digest(claimed_digest, body_digest)
                    or hmac.compare_digest(claimed_digest, body_digest.rstrip(b"="))
                )
            )
        except (ValueError, binascii.Error, ValidationError):
            return False


def make_recovery_router(
    settings: QStashRecovery, run_pending: Callable[[], Awaitable[object]],
) -> APIRouter:
    """Wake the existing durable worker. Repeated delivery grants no authority to repeat a write."""
    router = APIRouter()

    @router.post(RECOVERY_PATH, include_in_schema=False, status_code=204)
    async def wake(request: Request) -> Response:
        signatures = request.headers.getlist("upstash-signature")
        if len(signatures) != 1:
            raise HTTPException(status_code=403, detail="Invalid scheduled request.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > _MAX_BODY_LENGTH:
                raise HTTPException(status_code=413, detail="Scheduled request is too large.")
            body.extend(chunk)
        raw_body = bytes(body)
        if not settings.verifies(signatures[0], raw_body) or raw_body not in _RECOVERY_BODIES:
            raise HTTPException(status_code=403, detail="Invalid scheduled request.")
        await run_pending()
        return Response(status_code=204)

    return router
