"""Synthetic delivery polls with a real disposable PostgreSQL claim store."""

import hmac
import os
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from cryptography.fernet import Fernet

from grocer_backend.swiggy_oauth import StoredTokens
from grocer_backend.tracking import DeliveryStatus


@pytest.mark.asyncio
async def test_milestone_is_never_resent_after_uncertain_send_and_opt_out_is_immediate():
    from grocer_backend.delivery_milestones import DeliveryMilestones

    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    target = urlsplit(dsn)
    assert target.hostname == "127.0.0.1" and target.path == "/grocer_connect_test"
    schema = f"tracking_{uuid4().hex}"
    control = await asyncpg.connect(dsn)
    try:
        await control.execute(f"CREATE SCHEMA {schema}")
        async with asyncpg.create_pool(dsn, server_settings={"search_path": schema}) as pool:
            for name in ("local-connect", "local-delivery-tracking"):
                await pool.execute(Path(f"db/{name}.sql").read_text(encoding="utf-8"))
            recipient = "9000000011"
            secret = "disposable-key"
            sender = hmac.digest(secret.encode(), f"sender:{recipient}".encode(), "sha256")
            generation = "a" * 32
            encryption = Fernet(Fernet.generate_key())
            tokens = StoredTokens(
                cart_generation=generation, access_token="synthetic-access",
                refresh_token="synthetic-refresh", token_type="Bearer", expires_in=3600,
            )
            await pool.execute(
                "INSERT INTO swiggy_connections VALUES ($1, $2, clock_timestamp() + interval '1 hour')",
                sender, encryption.encrypt(tokens.model_dump_json().encode()),
            )

            store = DeliveryMilestones(pool, secret, encryption)
            async with pool.acquire() as db:
                await store.register(db, sender, recipient, generation, order_id="verified-order", address_id="verified-address")

            status_text = "PACKING"
            polls = []

            async def poll(db, sender_hash, order_id, address_id):
                assert sender_hash == sender
                assert (order_id, address_id) == ("verified-order", "verified-address")
                polls.append(status_text)
                return DeliveryStatus(
                    orderId=order_id, deliveryBy=None, serverNow=1_800_000_000_000,
                    statusText=status_text, pollIntervalSec=90,
                )

            sends = []

            async def send(to, text):
                assert to == recipient and "verified-order" not in text
                sends.append(text)
                raise TimeoutError

            await pool.execute("CREATE TABLE test_notification_policy (enabled boolean NOT NULL)")
            await pool.execute("INSERT INTO test_notification_policy VALUES (true)")

            async def enabled(db, sender_hash):
                assert sender_hash == sender
                return await db.fetchval("SELECT enabled FROM test_notification_policy")

            async def force_due():
                await pool.execute("UPDATE delivery_tracking SET next_poll_at = clock_timestamp()")

            await store.process_due(poll, send, enabled)
            restarted = DeliveryMilestones(pool, secret, encryption)
            await restarted.process_due(poll, send, enabled)
            assert polls == ["PACKING"]
            await force_due()
            await restarted.process_due(poll, send, enabled)
            assert len(sends) == 1

            await pool.execute("UPDATE test_notification_policy SET enabled = false")
            status_text = "OUT_FOR_DELIVERY"
            await force_due()
            await restarted.process_due(poll, send, enabled)
            assert len(sends) == 1

            await pool.execute("UPDATE test_notification_policy SET enabled = true")
            await force_due()
            await restarted.process_due(poll, send, enabled)
            assert len(sends) == 1

            status_text = "DELIVERED"
            await force_due()
            await restarted.process_due(poll, send, enabled)
            assert len(sends) == 2 and "delivered" in sends[-1].lower()
            assert await pool.fetchval(
                "SELECT encrypted_target IS NULL AND encrypted_recipient IS NULL FROM delivery_tracking",
            )
            async with pool.acquire() as db:
                await restarted.register(db, sender, recipient, generation, order_id="verified-order", address_id="verified-address")
            await force_due()
            await restarted.process_due(poll, send, enabled)
            assert len(sends) == 2

            # A provider throttle pauses the second store for this same shopper as well.
            async with pool.acquire() as db:
                for order_id in ("store-two", "store-three"):
                    await restarted.register(db, sender, recipient, generation, order_id=order_id, address_id="verified-address")

            throttled_orders = []

            async def rate_limited(db, sender_hash, order_id, address_id):
                throttled_orders.append(order_id)
                response = httpx.Response(
                    429, request=httpx.Request("POST", "https://example.test"), headers={"Retry-After": "900"},
                )
                response.raise_for_status()

            await restarted.process_due(rate_limited, send, enabled)
            assert len(throttled_orders) == 1
            assert await pool.fetchval(
                """
                SELECT bool_and(next_poll_at > clock_timestamp() + interval '14 minutes')
                FROM delivery_tracking WHERE encrypted_target IS NOT NULL
                """,
            )
    finally:
        await control.execute(f"DROP SCHEMA {schema} CASCADE")
        await control.close()
