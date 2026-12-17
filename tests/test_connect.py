import asyncio
import base64
import hashlib
import os
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import asyncpg
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.connect import ConnectService, OAuthProviderError, create_connect_router


@pytest.fixture
def database_url() -> str:
    value = os.environ.get("CONNECT_TEST_DATABASE_URL")
    if not value:
        pytest.skip("disposable PostgreSQL not configured")
    parsed = urlparse(value)
    if (
        parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
        or parsed.path != "/connect_test"
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("CONNECT_TEST_DATABASE_URL must target local connect_test")

    async def initialize() -> None:
        connection = await asyncpg.connect(value)
        try:
            await connection.execute(Path("migrations/012_connect.sql").read_text())
        finally:
            await connection.close()

    asyncio.run(initialize())
    return value


def test_handoff_requires_matching_sender_and_is_single_use(database_url: str) -> None:
    async def run() -> None:
        class Provider:
            async def exchange(self, code: str, verifier: str) -> dict[str, str]:
                return {}

        service = ConnectService(
            database_url, "15550000000", oauth_client_id="client",
            token_key=Fernet.generate_key(), provider=Provider(),
        )
        link = await service.start("+919876543210")
        token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
        assert await service.begin_oauth(token, "919876543211") is None
        results = await asyncio.gather(
            service.begin_oauth(token, "919876543210"),
            service.begin_oauth(token, "919876543210"),
        )
        assert sum(result is not None for result in results) == 1

    asyncio.run(run())


def test_start_route_rejects_invalid_number(database_url: str) -> None:
    app = FastAPI()
    app.include_router(create_connect_router(ConnectService(database_url, "15550000000")))
    with TestClient(app) as client:
        response = client.post("/api/connect/start", json={"phone_number": "not-a-phone"})
    assert response.status_code == 422


def test_start_route_fails_closed_when_oauth_is_not_configured(database_url: str) -> None:
    app = FastAPI()
    app.include_router(create_connect_router(ConnectService(database_url, "15550000000")))
    with TestClient(app) as client:
        response = client.post("/api/connect/start", json={"phone_number": "+919876543210"})
    assert response.status_code == 503


def test_oauth_callback_rejects_unverified_account_ownership(database_url: str) -> None:
    class Provider:
        calls = 0

        async def exchange(self, code: str, verifier: str) -> dict[str, str]:
            self.calls += 1
            assert code == "synthetic-code"
            assert len(verifier) >= 43
            return {"access_token": "synthetic-access", "refresh_token": "synthetic-refresh"}

    async def run() -> None:
        provider = Provider()
        token_key = Fernet.generate_key()
        service = ConnectService(
            database_url,
            "15550000000",
            oauth_client_id="synthetic-client",
            token_key=token_key,
            provider=provider,
        )
        link = await service.start("+919876543210")
        connection = await asyncpg.connect(database_url)
        try:
            row = await connection.fetchrow(
                "SELECT sender_hash FROM grocer_connect.handoffs ORDER BY expires_at DESC LIMIT 1"
            )
            assert isinstance(row["sender_hash"], bytes)
            assert b"919876543210" not in row["sender_hash"]
            sender_hash = row["sender_hash"]
        finally:
            await connection.close()
        handoff = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
        assert await service.begin_oauth(handoff, "919876543211") is None
        authorization = await service.begin_oauth(handoff, "919876543210")
        assert authorization is not None
        params = parse_qs(urlparse(authorization).query)
        assert params["redirect_uri"] == ["https://grocerr.vercel.app/"]
        assert params["code_challenge_method"] == ["S256"]
        state = params["state"][0]
        connection = await asyncpg.connect(database_url)
        try:
            state_row = await connection.fetchrow(
                "SELECT sender_hash, encrypted_verifier FROM grocer_connect.oauth_states "
                "WHERE state_hash = $1",
                hashlib.sha256(state.encode()).digest(),
            )
            assert state_row["sender_hash"] == sender_hash
            verifier = Fernet(token_key).decrypt(state_row["encrypted_verifier"])
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier).digest())
            assert params["code_challenge"] == [challenge.rstrip(b"=").decode()]
        finally:
            await connection.close()
        assert not await service.complete_oauth(state, "synthetic-code")
        assert not await service.complete_oauth(state, "synthetic-code")
        assert provider.calls == 0
        connection = await asyncpg.connect(database_url)
        try:
            assert not await connection.fetchval(
                "SELECT EXISTS (SELECT 1 FROM grocer_connect.oauth_states WHERE state_hash = $1)",
                hashlib.sha256(state.encode()).digest(),
            )
            encrypted = await connection.fetchval(
                "SELECT encrypted_tokens FROM grocer_connect.credentials WHERE sender_hash = $1",
                sender_hash,
            )
            assert encrypted is None
        finally:
            await connection.close()

    asyncio.run(run())


def test_provider_failure_does_not_connect_or_reuse_state(database_url: str) -> None:
    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            raise OAuthProviderError("synthetic provider failure")

    async def run() -> None:
        service = ConnectService(
            database_url, "15550000000", oauth_client_id="client",
            token_key=Fernet.generate_key(), provider=Provider(),
        )
        link = await service.start("+919876543211")
        token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
        authorization = await service.begin_oauth(token, "919876543211")
        assert authorization is not None
        state = parse_qs(urlparse(authorization).query)["state"][0]
        assert not await service.complete_oauth(state, "synthetic-code")
        assert not await service.complete_oauth(state, "synthetic-code")

    asyncio.run(run())


def test_expired_handoff_cannot_start_oauth(database_url: str) -> None:
    class Provider:
        async def exchange(self, code: str, verifier: str) -> dict[str, object]:
            return {}

    async def run() -> None:
        service = ConnectService(
            database_url, "15550000000", oauth_client_id="client",
            token_key=Fernet.generate_key(), provider=Provider(),
        )
        link = await service.start("+919876543212")
        token = parse_qs(urlparse(link).query)["text"][0].split(" ", 1)[1]
        connection = await asyncpg.connect(database_url)
        try:
            await connection.execute(
                "UPDATE grocer_connect.handoffs SET expires_at = now() - interval '1 second' "
                "WHERE token_hash = $1",
                hashlib.sha256(token.encode()).digest(),
            )
        finally:
            await connection.close()
        assert await service.begin_oauth(token, "919876543212") is None
        await service.purge_expired()

    asyncio.run(run())
