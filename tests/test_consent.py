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


def test_oauth_requires_matching_button_from_initiating_chat() -> None:
    dsn = os.environ.get("JOURNEY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    async def setup() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                         "014_pending_requests.sql", "015_oauth_consent.sql", "016_pending_handoff.sql"):
                await conn.execute(Path("migrations", name).read_text())
        finally:
            await conn.close()

    async def credentials() -> list[asyncpg.Record]:
        conn = await asyncpg.connect(dsn)
        try:
            return await conn.fetch("SELECT encrypted_tokens FROM grocer_connect.credentials")
        finally:
            await conn.close()

    async def event_completed(event: str) -> bool:
        conn = await asyncpg.connect(dsn)
        try:
            digest = hmac.digest(
                b"synthetic-dedupe-key-32-bytes-long",
                ("event" + chr(0) + event).encode(), "sha256",
            )
            return await conn.fetchval(
                "SELECT state = 'completed' FROM intake_work WHERE event_digest = $1", digest
            ) is True
        finally:
            await conn.close()

    def wait_processed(event: str) -> None:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if asyncio.run(event_completed(event)):
                return
            time.sleep(0.05)
        pytest.fail(f"event not completed: {event}")

    asyncio.run(setup())

    class Provider:
        calls = 0

        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            self.calls += 1
            return {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
                    "token_type": "Bearer", "expires_in": 3600}

    class Outbound:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []
            self.buttons: list[tuple[str, str, str]] = []

        async def send(self, sender: str, text: str) -> None:
            self.sent.append((sender, text))

        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            self.buttons.append((sender, button_id, text))
            return "synthetic-confirmation-message"

    settings = RuntimeSettings(
        database_url=dsn, whatsapp_number="15550000000", whatsapp_phone_number_id="123456",
        oauth_client_id="synthetic-client", token_key=Fernet.generate_key(),
        webhook_secret="synthetic-secret", webhook_verify_token="synthetic-verify",
        dedupe_key=b"synthetic-dedupe-key-32-bytes-long",
        effect_key=b"synthetic-effect-key-32-bytes-long",
    )
    provider = Provider()
    outbound = Outbound()
    app = create_app(settings, provider, outbound, consent_enabled=True)

    def post(client: TestClient, message: dict[str, object]) -> None:
        payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{
            "field": "messages", "value": {"messaging_product": "whatsapp",
                "metadata": {"phone_number_id": "123456"}, "messages": [message]},
        }]}]}
        body = json.dumps(payload).encode()
        digest = hmac.new(b"synthetic-secret", body, hashlib.sha256).hexdigest()
        assert client.post("/webhook", content=body,
                           headers={"X-Hub-Signature-256": f"sha256={digest}"}).status_code == 200

    async def no_ready_handoff() -> bool:
        from app.pending import PendingHandoff

        pool = await asyncpg.create_pool(dsn)
        try:
            return await PendingHandoff(pool, settings.effect_key).claim() is None
        finally:
            await pool.close()

    with TestClient(app) as client:
        post(client, {"id": "pending-before-connect", "from": "919876543231",
                      "type": "text", "text": {"body": "find synthetic oats"}})
        wait_processed("pending-before-connect")
        assert asyncio.run(no_ready_handoff())
        assert len(outbound.sent) == 1
        start = client.post("/api/connect/start", json={"phone_number": "+919876543231"})
        handoff = parse_qs(urlparse(start.json()["whatsapp_url"]).query)["text"][0]
        post(client, {"id": "consent-connect", "from": "919876543231",
                      "type": "text", "text": {"body": handoff}})
        deadline = time.monotonic() + 5
        while len(outbound.sent) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(outbound.sent) == 2
        state = parse_qs(urlparse(outbound.sent[1][1]).query)["state"][0]
        exchange_started = int(time.time())
        response = client.get("/", params={"code": "synthetic-code", "state": state})
        assert response.status_code == 200
        assert "confirm" in response.text.lower()
        assert provider.calls == 1
        assert len(outbound.buttons) == 1
        assert "own swiggy account" in outbound.buttons[0][2].lower()
        assert "cannot verify" in outbound.buttons[0][2].lower()
        assert asyncio.run(credentials()) == []
        assert client.get("/", params={"code": "synthetic-code", "state": state}).status_code == 400
        assert provider.calls == 1
        button_id = outbound.buttons[0][1]
        def button(event: str, sender: str) -> dict[str, object]:
            return {"id": event, "from": sender, "type": "interactive",
                    "context": {"id": "synthetic-confirmation-message"},
                    "interactive": {"type": "button_reply", "button_reply": {"id": button_id}}}
        post(client, {"id": "consent-text", "from": "919876543231",
                      "type": "text", "text": {"body": "yes"}})
        post(client, button("consent-wrong", "919876543232"))
        wrong_context = button("consent-wrong-context", "919876543231")
        wrong_context["context"] = {"id": "another-message"}
        post(client, wrong_context)
        for event in ("consent-text", "consent-wrong", "consent-wrong-context"):
            wait_processed(event)
        assert asyncio.run(credentials()) == []
        assert asyncio.run(no_ready_handoff())
        post(client, button("consent-right", "919876543231"))
        deadline = time.monotonic() + 5
        rows = []
        while not rows and time.monotonic() < deadline:
            rows = asyncio.run(credentials())
            time.sleep(0.05)
        assert len(rows) == 1
        assert b"synthetic-access" not in bytes(rows[0]["encrypted_tokens"])
        tokens = json.loads(Fernet(settings.token_key).decrypt(rows[0]["encrypted_tokens"]))
        assert exchange_started + 3600 <= tokens["expires_at"] <= int(time.time()) + 3600
        wait_processed("consent-right")
        post(client, button("consent-replay", "919876543231"))
        wait_processed("consent-replay")
        assert len(asyncio.run(credentials())) == 1

        async def verify_durable_handoff() -> None:
            from app.pending import PendingHandoff

            pool = await asyncpg.create_pool(dsn)
            try:
                handoff = PendingHandoff(pool, settings.effect_key)
                claim = await handoff.claim()
                assert claim is not None
                assert claim.shopper_id == "919876543231"
                assert claim.payload["text"]["body"] == "find synthetic oats"
                assert await handoff.claim() is None
                async with pool.acquire() as conn:
                    await conn.execute(
                        "UPDATE pending_requests SET lease_until = now() - interval '1 second' "
                        "WHERE event_hash = $1", claim.request_id,
                    )
                assert not await handoff.release(claim)
                restarted = PendingHandoff(pool, settings.effect_key)
                recovered = await restarted.claim()
                assert recovered is not None and recovered.request_id == claim.request_id
                assert recovered.payload == claim.payload
            finally:
                await pool.close()

        asyncio.run(verify_durable_handoff())


def test_ambiguous_oauth_exchange_is_never_retried() -> None:
    from app.connect import ConnectService, OAuthProviderError

    dsn = os.environ.get("JOURNEY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Provider:
        calls = 0

        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            self.calls += 1
            raise OAuthProviderError("synthetic uncertain exchange")

    class Outbound:
        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            raise AssertionError("no confirmation after uncertain exchange")

    async def run() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            for name in ("012_connect.sql", "015_oauth_consent.sql"):
                await conn.execute(Path("migrations", name).read_text())
        finally:
            await conn.close()
        provider = Provider()
        service = ConnectService(
            dsn, "15550000000", oauth_client_id="synthetic",
            token_key=Fernet.generate_key(), provider=provider, consent_outbound=Outbound(),
        )
        link = await service.start("+919876543233")
        handoff = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
        authorize = await service.begin_oauth(handoff, "919876543233")
        assert authorize is not None
        state = parse_qs(urlparse(authorize).query)["state"][0]
        assert not await service.complete_oauth(state, "synthetic-code")
        assert not await service.complete_oauth(state, "synthetic-code")
        assert provider.calls == 1

    asyncio.run(run())


def test_disabled_consent_configuration_purges_expired_consent() -> None:
    from app.connect import ConnectService

    dsn = os.environ.get("JOURNEY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    async def run() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            for name in ("012_connect.sql", "015_oauth_consent.sql"):
                await conn.execute(Path("migrations", name).read_text())
            await conn.execute(
                "INSERT INTO grocer_connect.oauth_consents "
                "(consent_hash, sender_hash, encrypted_tokens, state, expires_at) "
                "VALUES ($1, $2, $3, 'uncertain', now() - interval '1 second')",
                b"synthetic-expired-consent", b"synthetic-expired-sender", b"encrypted",
            )
            service = ConnectService(dsn, "15550000000")
            await service.purge_expired()
            assert not await conn.fetchval(
                "SELECT EXISTS(SELECT 1 FROM grocer_connect.oauth_consents WHERE consent_hash = $1)",
                b"synthetic-expired-consent",
            )
        finally:
            await conn.close()

    asyncio.run(run())


def test_expired_button_is_consumed_without_activating() -> None:
    from app.connect import ConnectService
    from app.queue import WorkQueue
    from app.worker import ConnectWorker

    dsn = os.environ.get("WORKER_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Outbound:
        async def send(self, sender: str, text: str) -> None:
            raise AssertionError("expired confirmation sends nothing")

        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            raise AssertionError("expired confirmation sends nothing")

    async def run() -> None:
        pool = await asyncpg.create_pool(dsn)
        try:
            async with pool.acquire() as conn:
                for name in ("011_durable_queue.sql", "012_connect.sql", "013_worker.sql",
                             "014_pending_requests.sql", "015_oauth_consent.sql", "016_pending_handoff.sql"):
                    await conn.execute(Path("migrations", name).read_text())
            outbound = Outbound()
            service = ConnectService(dsn, "15550000000", token_key=Fernet.generate_key(),
                                     consent_outbound=outbound)
            sender = "919876543234"
            token = "A" * 43
            sender_hash = hmac.digest(service.sender_key, sender.encode(), "sha256")
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.oauth_consents "
                    "(consent_hash, sender_hash, encrypted_tokens, message_id, state, expires_at) "
                    "VALUES ($1, $2, $3, $4, 'sent', now() - interval '1 second')",
                    hashlib.sha256(token.encode()).digest(), sender_hash, b"encrypted", "synthetic-msg",
                )
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            worker = ConnectWorker(queue, pool, b"synthetic-worker-key-32-bytes-long", service, outbound)
            assert await queue.enqueue("synthetic-expired-button", sender, {
                "type": "interactive", "context": {"id": "synthetic-msg"},
                "interactive": {"type": "button_reply",
                                "button_reply": {"id": "oauth_confirm:" + token}},
            })
            assert await worker.process_once() == "rejected"
            async with pool.acquire() as conn:
                assert not await conn.fetchval(
                    "SELECT EXISTS(SELECT 1 FROM grocer_connect.credentials WHERE sender_hash = $1)",
                    sender_hash,
                )
                assert await conn.fetchval(
                    "SELECT state FROM intake_work WHERE event_digest = $1",
                    hmac.digest(b"synthetic-test-key-32-bytes-long!!",
                                ("event" + chr(0) + "synthetic-expired-button").encode(), "sha256"),
                ) == "completed"
            next_sender = "919876543237"
            next_token = "B" * 43
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO grocer_connect.oauth_consents "
                    "(consent_hash, sender_hash, encrypted_tokens, state, expires_at) "
                    "VALUES ($1, $2, $3, 'sending', now() + interval '10 minutes')",
                    hashlib.sha256(next_token.encode()).digest(),
                    hmac.digest(service.sender_key, next_sender.encode(), "sha256"), b"encrypted",
                )
            assert await queue.enqueue("synthetic-early-button", next_sender, {
                "type": "interactive", "context": {"id": "synthetic-msg"},
                "interactive": {"type": "button_reply",
                                "button_reply": {"id": "oauth_confirm:" + next_token}},
            })
            assert await queue.enqueue("synthetic-following-request", next_sender, {
                "type": "text", "text": {"body": "hello"},
            })
            assert await worker.process_once() == "rejected"
            following = await queue.claim()
            assert following is not None and following.event_id == "synthetic-following-request"
        finally:
            await pool.close()

    asyncio.run(run())


def test_tampered_sender_binding_refuses_oauth_exchange() -> None:
    from app.connect import ConnectService

    dsn = os.environ.get("JOURNEY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")

    class Provider:
        calls = 0

        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            self.calls += 1
            return {}

    class Outbound:
        async def send_confirmation(self, sender: str, button_id: str, text: str) -> str:
            raise AssertionError("sender binding mismatch must not send")

    async def run() -> None:
        conn = await asyncpg.connect(dsn)
        key = Fernet.generate_key()
        provider = Provider()
        service = ConnectService(dsn, "15550000000", oauth_client_id="synthetic", token_key=key,
                                 provider=provider, consent_outbound=Outbound())
        try:
            for name in ("012_connect.sql", "015_oauth_consent.sql"):
                await conn.execute(Path("migrations", name).read_text())
            link = await service.start("+919876543235")
            handoff = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
            authorize = await service.begin_oauth(handoff, "919876543235")
            assert authorize is not None
            state = parse_qs(urlparse(authorize).query)["state"][0]
            await conn.execute(
                "UPDATE grocer_connect.oauth_states SET encrypted_sender = $2 WHERE state_hash = $1",
                hashlib.sha256(state.encode()).digest(), Fernet(key).encrypt(b"919876543236"),
            )
            assert not await service.complete_oauth(state, "synthetic-code")
            assert provider.calls == 0
        finally:
            await conn.close()

    asyncio.run(run())
