"""Exercise confirmed delivery milestones through signed recovery and synthetic providers."""

import hmac
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from test_checkout_flow import Provider, address_lookup, force_due
from test_scheduled_recovery import BODY, CURRENT, DESTINATION, HOST, NEXT, signature

from grocer_backend.addresses import (
    AddressWorker,
    ReconnectRequired,
    SavedAddressesUnavailable,
)
from grocer_backend.scheduled_recovery import (
    RECOVERY_PATH,
    QStashRecovery,
    make_recovery_router,
)
from grocer_backend.swiggy_oauth import TOKEN_URL, StoredTokens, SwiggyAuthorization
from grocer_backend.whatsapp_delivery import WhatsAppDelivery


@pytest.mark.asyncio
async def test_signed_milestones_track_the_exact_receipt_once_and_respect_deletion():
    from grocer_backend.checkout_flow import (
        CheckoutClaim,
        CheckoutFlow,
        IssuedCheckoutPrompt,
    )
    from grocer_backend.checkout_provider import SwiggyCheckout
    from grocer_backend.checkout_recovery import CheckoutRecovery
    from grocer_backend.delivery_worker import (
        DeliveryMilestoneWorker,
        delivery_status_poll,
    )

    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    assert urlsplit(dsn).hostname == "127.0.0.1" and urlsplit(dsn).path == "/grocer_connect_test"
    schema = f"delivery_{uuid4().hex}"
    control = await asyncpg.connect(dsn)
    try:
        await control.execute(f"CREATE SCHEMA {schema}")
        async with asyncpg.create_pool(dsn, server_settings={"search_path": schema}) as pool:
            for name in ("local-connect", "local-shopping", "local-checkout", "local-privacy", "local-delivery-tracking"):
                await pool.execute(Path(f"db/{name}.sql").read_text(encoding="utf-8"))
            secret = "0123456789012345678901234567890123456789"
            recipient = "9000000001"
            sender_hash = hmac.digest(secret.encode(), f"sender:{recipient}".encode(), "sha256")
            generation = "1" * 32
            encryption = Fernet(Fernet.generate_key())
            stored = StoredTokens(
                access_token="synthetic-access", refresh_token="synthetic-refresh",
                token_type="Bearer", expires_in=3600, cart_generation=generation,
            )
            await pool.execute(
                "INSERT INTO swiggy_connections VALUES ($1, $2, clock_timestamp() + interval '1 hour')",
                sender_hash, encryption.encrypt(stored.model_dump_json().encode()),
            )
            digest = hmac.digest(
                secret.encode(), b"connection\0" + sender_hash + generation.encode(), "sha256",
            )
            await pool.execute(
                """
                INSERT INTO shopping_checkout_receipt
                    (attempt_id, sender_hash, generation_digest, encrypted_orders, expires_at)
                VALUES ($1, $2, $3, $4, clock_timestamp() + interval '1 hour')
                """,
                uuid4(), sender_hash, digest, encryption.encrypt(json.dumps(["unrelated-order"]).encode()),
            )

            stage = "PACKING"
            swiggy_calls = []
            meta_calls = []

            async def swiggy(request):
                payload = json.loads(request.content)
                if str(request.url) == TOKEN_URL:
                    assert payload == {"grant_type": "refresh_token", "refresh_token": "synthetic-refresh"}
                    swiggy_calls.append("refresh")
                    return httpx.Response(200, json={
                        "access_token": "refreshed-access", "refresh_token": "refreshed-refresh",
                        "token_type": "Bearer", "expires_in": 3600,
                    })
                assert payload["params"] == {
                    "name": "get_delivery_status",
                    "arguments": {"orderId": "order-synthetic", "addressId": "delivery-address"},
                }
                swiggy_calls.append(stage)
                if len(swiggy_calls) == 1:
                    assert request.headers["authorization"] == "Bearer synthetic-access"
                    return httpx.Response(401)
                assert request.headers["authorization"] == "Bearer refreshed-access"
                return httpx.Response(200, json={
                    "id": 1, "jsonrpc": "2.0", "result": {"structuredContent": {
                        "success": True, "data": {
                            "orderId": "order-synthetic", "deliveryBy": None, "serverNow": 1_800_000_000_000,
                            "statusText": stage, "pollIntervalSec": 90,
                        },
                    }},
                })

            async def meta(request):
                payload = json.loads(request.content)
                assert payload["to"] == recipient
                assert "order-synthetic" not in payload["text"]["body"]
                meta_calls.append(payload["text"]["body"])
                raise httpx.ReadTimeout("Synthetic unknown send", request=request)

            delivery = WhatsAppDelivery(pool, encryption, "test-sender", "synthetic-meta", httpx.MockTransport(meta))
            checkout = CheckoutFlow(secret.encode(), encryption, execution_enabled=True)
            transport = httpx.MockTransport(swiggy)
            shopping = AddressWorker(pool, secret, encryption, SwiggyAuthorization("synthetic", secret), transport)
            poll = delivery_status_poll(
                encryption, transport, call=shopping._call, refresh=shopping._refresh,
                reconnect=ReconnectRequired, unavailable=(SavedAddressesUnavailable,),
            )
            worker = DeliveryMilestoneWorker(pool, secret, encryption, checkout, poll, delivery.send_once)
            provider = SwiggyCheckout(Provider())
            async with pool.acquire() as db:
                prompt = await checkout.prepare(db, sender_hash, generation, provider, address_lookup, choice="Google Pay")
                assert isinstance(prompt, IssuedCheckoutPrompt)
                async with db.transaction():
                    claim = await checkout.claim_tap(
                        db, sender_hash, generation, provider, address_lookup, f"checkout:{prompt.button_id}",
                    )
                    assert isinstance(claim, CheckoutClaim)
                    await checkout.bind_recipient(db, claim, encryption.encrypt(recipient.encode()))
                assert "payment is pending" in await checkout.send(db, provider, claim)
                assert await db.fetchval("SELECT count(*) FROM delivery_tracking") == 0
                await force_due(db)

            @asynccontextmanager
            async def open_provider(_db, sender):
                assert sender == sender_hash
                yield generation, provider

            recovery = CheckoutRecovery(pool, checkout, encryption)

            async def process_signed_recovery():
                await recovery.process_due(open_provider, on_confirmed=worker.on_confirmed)
                await worker.process_due()

            app = FastAPI()
            app.include_router(make_recovery_router(QStashRecovery(DESTINATION, CURRENT, NEXT), process_signed_recovery))
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
                missing = await client.post(RECOVERY_PATH, content=BODY)
                assert missing.status_code == 403
                assert not swiggy_calls and not meta_calls

                async def wake():
                    response = await client.post(
                        RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": signature()},
                    )
                    assert response.status_code == 204

                await pool.execute(
                    "INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message) VALUES ($1, $2, $3)",
                    "pending-request", sender_hash, encryption.encrypt(b"synthetic queued request"),
                )
                await wake()
                assert not swiggy_calls and not meta_calls
                await pool.execute("UPDATE shopping_inbox SET processed_at = clock_timestamp()")
                await wake()
                assert len(meta_calls) == 1 and swiggy_calls == ["PACKING", "refresh", "PACKING"]
                await pool.execute("UPDATE delivery_tracking SET next_poll_at = clock_timestamp()")
                await wake()
                assert len(meta_calls) == 1

                await pool.execute("INSERT INTO shopper_preferences (sender_hash, delivery_notifications) VALUES ($1, false)", sender_hash)
                await pool.execute("UPDATE delivery_tracking SET next_poll_at = clock_timestamp()")
                stage = "OUT_FOR_DELIVERY"
                await wake()
                assert len(meta_calls) == 1

                await pool.execute("UPDATE shopper_preferences SET delivery_notifications = true")
                await pool.execute("INSERT INTO shopper_deletion_pending (sender_hash) VALUES ($1)", sender_hash)
                await pool.execute("UPDATE delivery_tracking SET next_poll_at = clock_timestamp()")
                stage = "DELIVERED"
                await wake()
                assert len(meta_calls) == 1
                assert await pool.fetchval("SELECT count(*) FROM delivery_tracking") == 0
                assert "DELIVERED" not in swiggy_calls
    finally:
        await control.execute(f"DROP SCHEMA {schema} CASCADE")
        await control.close()
