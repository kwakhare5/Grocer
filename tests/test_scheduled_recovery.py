"""Exercise scheduled recovery through its HTTP boundary."""

import base64
import hashlib
import hmac
import json
import time

import httpx
import pytest
from fastapi import FastAPI

from grocer_backend.scheduled_recovery import (
    RECOVERY_PATH,
    QStashRecovery,
    make_recovery_router,
)

HOST = "https://preview.example.test"
DESTINATION = HOST + RECOVERY_PATH
CURRENT = "synthetic-current"
NEXT = "synthetic-next"
BODY = b'{"action":"recover"}'


def b64(raw: bytes) -> bytes:
    return base64.urlsafe_b64encode(raw).rstrip(b"=")


def signature(key: str = CURRENT, **overrides: object) -> str:
    now = int(time.time())
    claims: dict[str, object] = {
        "iss": "Upstash", "sub": DESTINATION, "exp": now + 60,
        "nbf": now - 60, "iat": now - 60, "jti": "synthetic",
        "body": base64.urlsafe_b64encode(hashlib.sha256(BODY).digest()).decode(),
    }
    claims.update(overrides)
    payload = b".".join((b64(b'{"alg":"HS256","typ":"JWT"}'), b64(json.dumps(claims).encode())))
    return (payload + b"." + b64(hmac.digest(key.encode(), payload, "sha256"))).decode()


@pytest.mark.asyncio
async def test_schedule_validates_rotating_keys_and_raw_body_before_invoking_worker() -> None:
    wakes = []

    async def process() -> None:
        wakes.append("wake")

    app = FastAPI()
    app.include_router(make_recovery_router(QStashRecovery(DESTINATION, CURRENT, NEXT), process))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
        missing = await client.post(RECOVERY_PATH, content=BODY)
        wrong_key = await client.post(RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": signature("other")})
        tampered = await client.post(RECOVERY_PATH, content=BODY + b" ", headers={"Upstash-Signature": signature()})
        duplicate = await client.post(
            RECOVERY_PATH, content=BODY,
            headers=[("Upstash-Signature", signature()), ("Upstash-Signature", signature())],
        )
        assert [missing.status_code, wrong_key.status_code, tampered.status_code, duplicate.status_code] == [403] * 4
        assert not wakes

        for key in (CURRENT, NEXT):
            accepted = await client.post(RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": signature(key)})
            assert accepted.status_code == 204
            assert accepted.content == b""
        assert wakes == ["wake", "wake"]


@pytest.mark.asyncio
async def test_schedule_rejects_other_destinations_and_invalid_claim_windows() -> None:
    async def process() -> None:
        pytest.fail("Invalid wake-up must not run the worker")

    app = FastAPI()
    app.include_router(make_recovery_router(QStashRecovery(DESTINATION, CURRENT, NEXT), process))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
        now = int(time.time())
        for supplied in (
            signature(sub=HOST + "/internal/connect/process"),
            signature(iss="someone-else"),
            signature(exp=now - 1),
            signature(nbf=now + 10),
            signature(exp=True),
            signature(iat=now + 10),
            "broken",
        ):
            response = await client.post(RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": supplied})
            assert response.status_code == 403

        oversized = await client.post(RECOVERY_PATH, content=b"x" * 2048, headers={"Upstash-Signature": signature()})
        assert oversized.status_code == 413


@pytest.mark.asyncio
async def test_schedule_reports_worker_failure_for_provider_retry() -> None:
    async def process() -> None:
        raise RuntimeError("Synthetic worker outage")

    app = FastAPI()
    app.include_router(make_recovery_router(QStashRecovery(DESTINATION, CURRENT, NEXT), process))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url=HOST,
    ) as client:
        response = await client.post(RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": signature()})
        assert response.status_code == 500
