import asyncio
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import asyncpg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.main import RuntimeSettings, create_app


def test_synthetic_connect_journey_and_duplicate_delivery() -> None:
    dsn = os.environ.get("JOURNEY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")
    parsed = urlparse(dsn)
    if (
        parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.path != "/journey_test"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("JOURNEY_TEST_DATABASE_URL must target local journey_test")

    async def initialize() -> None:
        connection = await asyncpg.connect(dsn)
        try:
            for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql", "014_pending_requests.sql", "016_pending_handoff.sql"):
                await connection.execute(Path("migrations", name).read_text())
        finally:
            await connection.close()

    asyncio.run(initialize())

    class Provider:
        calls = 0

        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            self.calls += 1
            assert code == "synthetic-code"
            assert len(verifier) >= 43
            return {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}

    class Outbound:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []

        async def send(self, sender: str, text: str) -> None:
            self.sent.append((sender, text))

    outbound = Outbound()
    settings = RuntimeSettings(
        database_url=dsn,
        whatsapp_number="15550000000",
        whatsapp_phone_number_id="123456",
        oauth_client_id="synthetic-client",
        token_key=Fernet.generate_key(),
        webhook_secret="synthetic-secret",
        webhook_verify_token="synthetic-verify",
        dedupe_key=b"synthetic-dedupe-key-32-bytes-long",
        effect_key=b"synthetic-effect-key-32-bytes-long",
    )
    provider = Provider()
    app = create_app(settings, provider, outbound)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        start = client.post("/api/connect/start", json={"phone_number": "+919876543210"})
        assert start.status_code == 200
        handoff = parse_qs(urlparse(start.json()["whatsapp_url"]).query)["text"][0]
        payload = {
            "object": "whatsapp_business_account",
            "entry": [{"changes": [{"field": "messages", "value": {
                "messaging_product": "whatsapp",
                "metadata": {"phone_number_id": "123456"},
                "messages": [{"id": "synthetic-journey-event", "from": "919876543210",
                              "type": "text", "text": {"body": handoff}}],
            }}]}],
        }
        body = json.dumps(payload).encode()
        digest = hmac.new(b"synthetic-secret", body, hashlib.sha256).hexdigest()
        headers = {"X-Hub-Signature-256": f"sha256={digest}"}
        assert client.post("/webhook", content=body, headers=headers).status_code == 200
        assert client.post("/webhook", content=body, headers=headers).status_code == 200
        deadline = time.monotonic() + 5
        while not outbound.sent and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(outbound.sent) == 1
        assert outbound.sent[0][0] == "919876543210"
        state = parse_qs(urlparse(outbound.sent[0][1]).query)["state"][0]
        callback = client.get("/", params={"code": "synthetic-code", "state": state})
        assert callback.status_code == 400
        assert "could not be completed" in callback.text.lower()
        assert provider.calls == 0
        replay = client.get("/", params={"code": "synthetic-code", "state": state})
        assert replay.status_code == 400
        assert len(outbound.sent) == 1
