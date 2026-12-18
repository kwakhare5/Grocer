import json
from datetime import datetime, timezone

import asyncpg
from cryptography.fernet import Fernet


class LocalConnectionVault:
    def __init__(self, database_url: str, key: bytes) -> None:
        self.database_url = database_url
        self.cipher = Fernet(key)

    async def save(self, access_token: str, refresh_token: str, expires_at: datetime) -> None:
        if (
            not isinstance(access_token, str) or not access_token
            or not isinstance(refresh_token, str) or not refresh_token
            or expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc)
        ):
            raise ValueError("Invalid credentials")
        encrypted = self.cipher.encrypt(
            json.dumps({"access_token": access_token, "refresh_token": refresh_token}).encode()
        )
        conn = await asyncpg.connect(self.database_url)
        try:
            await conn.execute(
                """INSERT INTO grocer_local_connection.credentials (id, encrypted_tokens, expires_at)
                   VALUES (1, $1, $2)
                   ON CONFLICT (id) DO UPDATE SET encrypted_tokens = EXCLUDED.encrypted_tokens,
                       expires_at = EXCLUDED.expires_at, updated_at = now()""",
                encrypted,
                expires_at,
            )
        finally:
            await conn.close()

    async def load(self) -> dict[str, str | datetime | None] | None:
        conn = await asyncpg.connect(self.database_url)
        try:
            row = await conn.fetchrow(
                "SELECT encrypted_tokens, expires_at FROM grocer_local_connection.credentials WHERE id = 1"
            )
        finally:
            await conn.close()
        if row is None:
            return None
        result = json.loads(self.cipher.decrypt(bytes(row["encrypted_tokens"])))
        if not isinstance(result, dict) or not all(
            isinstance(result.get(k), str) and result[k] for k in ("access_token", "refresh_token")
        ):
            raise ValueError("Invalid stored credentials")
        return {
            "access_token": result["access_token"] if row["expires_at"] > datetime.now(timezone.utc) else None,
            "refresh_token": result["refresh_token"],
            "expires_at": row["expires_at"],
        }
