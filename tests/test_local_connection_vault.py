import asyncio
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import asyncpg
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.local_connection_vault import LocalConnectionVault


def test_owner_credentials_survive_restart_without_plaintext_storage() -> None:
    dsn = os.environ.get("CONNECT_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("disposable PostgreSQL not configured")
    key = Fernet.generate_key()

    async def initialize() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            await conn.execute(Path("migrations/017_local_connection.sql").read_text())
        finally:
            await conn.close()

    asyncio.run(initialize())
    app = FastAPI()

    @app.post("/connect")
    async def connect() -> dict[str, bool]:
        vault = LocalConnectionVault(dsn, key)
        await vault.save(
            "synthetic-access", "synthetic-refresh",
            datetime.now(timezone.utc) + timedelta(hours=1),
        )
        return {"saved": True}

    @app.get("/connection")
    async def read_connection() -> dict[str, bool]:
        vault = LocalConnectionVault(dsn, key)
        credentials = await vault.load()
        return {"available": credentials is not None}

    with TestClient(app) as client:
        assert client.post("/connect").json() == {"saved": True}
        assert client.get("/connection").json() == {"available": True}

    async def inspect() -> None:
        conn = await asyncpg.connect(dsn)
        try:
            ciphertext = await conn.fetchval(
                "SELECT encrypted_tokens FROM grocer_local_connection.credentials WHERE id = 1"
            )
            assert b"synthetic-access" not in bytes(ciphertext)
            assert b"synthetic-refresh" not in bytes(ciphertext)
            await conn.execute(
                "UPDATE grocer_local_connection.credentials SET expires_at = now() - interval '1 second'"
            )
        finally:
            await conn.close()
        expired = await LocalConnectionVault(dsn, key).load()
        assert expired is not None
        assert expired["access_token"] is None
        assert expired["refresh_token"] == "synthetic-refresh"

    asyncio.run(inspect())
