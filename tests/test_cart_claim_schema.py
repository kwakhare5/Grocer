"""Verify claim constraints and retention on disposable PostgreSQL."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import pytest


@pytest.mark.asyncio
async def test_cart_claim_retains_block_after_expiry_and_cascades_on_disconnect():
    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    target = urlsplit(dsn)
    assert target.hostname == "127.0.0.1" and target.path == "/grocer_connect_test"
    connection = await asyncpg.connect(dsn)
    try:
        async with connection.transaction():
            await connection.execute("CREATE TEMP TABLE cart_claim_test_scope (unused boolean)")
            await connection.execute("SET LOCAL search_path TO pg_temp")
            await connection.execute(Path("db/local-connect.sql").read_text(encoding="utf-8"))
            await connection.execute(Path("db/local-cart-claims.sql").read_text(encoding="utf-8"))

            sender = b"synthetic-sender"
            digest = b"x" * 32
            await connection.execute(
                "INSERT INTO swiggy_connections VALUES ($1, $2, clock_timestamp())",
                sender, b"synthetic-encrypted-tokens",
            )
            for sql in (
                "INSERT INTO shopping_cart_claim VALUES ($1, NULL, clock_timestamp())",
                "INSERT INTO shopping_cart_claim VALUES ($1, 'short'::bytea, clock_timestamp())",
                "INSERT INTO shopping_cart_claim VALUES ($1, decode(repeat('00', 32), 'hex'), NULL)",
            ):
                with pytest.raises(asyncpg.CheckViolationError):
                    async with connection.transaction():
                        await connection.execute(sql, sender)

            await connection.execute(
                "INSERT INTO shopping_cart_claim VALUES ($1, $2, clock_timestamp() - interval '1 second')",
                sender, digest,
            )
            await connection.execute(
                """
                UPDATE shopping_cart_claim
                SET target_digest = NULL, target_expires_at = NULL
                WHERE target_expires_at <= clock_timestamp()
                """
            )
            claim = await connection.fetchrow(
                """
                SELECT target_digest, target_expires_at, write_denied
                FROM shopping_cart_claim WHERE sender_hash = $1
                """,
                sender,
            )
            assert claim is not None and tuple(claim) == (None, None, False)

            with pytest.raises(asyncpg.UniqueViolationError):
                async with connection.transaction():
                    await connection.execute(
                        "INSERT INTO shopping_cart_claim VALUES ($1, $2, clock_timestamp())", sender, digest,
                    )

            await connection.execute(
                "UPDATE shopping_cart_claim SET write_denied = true WHERE sender_hash = $1", sender,
            )
            assert await connection.fetchval(
                "SELECT write_denied FROM shopping_cart_claim WHERE sender_hash = $1", sender,
            )
            with pytest.raises(asyncpg.CheckViolationError):
                async with connection.transaction():
                    await connection.execute(
                        """
                        UPDATE shopping_cart_claim
                        SET target_digest = $2, target_expires_at = clock_timestamp()
                        WHERE sender_hash = $1
                        """,
                        sender, digest,
                    )

            await connection.execute("DELETE FROM swiggy_connections WHERE sender_hash = $1", sender)
            assert await connection.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
    finally:
        await connection.close()
