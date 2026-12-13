"""Exercise privacy deletion and scheduled recovery through signed WhatsApp."""

import json
from pathlib import Path

import httpx
import pytest
import test_connect_handoff
from cryptography.fernet import Fernet
from test_connect_handoff import PHONE, TOKEN_KEY, deliver, exchange, process, start
from test_order_history import detail, summary
from test_prose import SettingsShopper, connect

local_app = test_connect_handoff.local_app


class PrivacyProvider(SettingsShopper):
    def __init__(self):
        super().__init__()
        self.active = False
        self.require_refresh = False
        self.refresh_count = 0
        self.order_calls = []

    def handle(self, request):
        body = json.loads(request.content)
        if body.get("grant_type") == "refresh_token":
            self.refresh_count += 1
            return httpx.Response(200, json={
                "access_token": "refreshed-synthetic", "refresh_token": "synthetic-refresh",
                "token_type": "Bearer", "expires_in": 3600,
            })
        params = body.get("params", {})
        if params.get("name") == "get_orders":
            self.order_calls.append("active orders")
            if self.require_refresh and request.headers["Authorization"] != "Bearer refreshed-synthetic":
                return httpx.Response(401)
            order = summary()
            order.update({"status": "packing", "currentStatus": "packing", "isActive": True})
            data = {"orders": [order] if self.active else [], "hasMore": False}
        elif params.get("name") == "get_order_details":
            assert params["arguments"] == {"orderId": "provider-order-secret"}
            self.order_calls.append("exact details")
            data = detail()
        else:
            return super().handle(request)
        return httpx.Response(200, json={
            "jsonrpc": "2.0", "id": 1, "result": {"structuredContent": data},
        })


async def privacy_chat(local_app, provider):
    client, db = local_app
    for name in ("privacy", "checkout"):
        await db.execute(Path(f"db/local-{name}.sql").read_text(encoding="utf-8"))
    return await connect(client, provider)


INITIAL = PrivacyProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, INITIAL)], indirect=True)
async def test_deletion_retries_401_with_refresh_before_deciding_to_retain(local_app):
    _, db = local_app
    chat = await privacy_chat(local_app, INITIAL)
    INITIAL.require_refresh = True
    await chat("Delete my data")
    assert "disconnected" in await chat("", INITIAL.button)
    assert INITIAL.refresh_count == 1
    assert await db.fetchval("SELECT count(*) FROM swiggy_connections") == 0


RECOVERY = PrivacyProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, RECOVERY)], indirect=True)
async def test_legacy_connection_recovers_active_deletion_and_blocks_reconnect_admission(local_app):
    client, db = local_app
    chat = await privacy_chat(local_app, RECOVERY)
    encryption = Fernet(TOKEN_KEY)
    original = await db.fetchval("SELECT encrypted_tokens FROM swiggy_connections")
    old_tokens = json.loads(encryption.decrypt(original))
    del old_tokens["cart_generation"]
    await db.execute("UPDATE swiggy_connections SET encrypted_tokens = $1",
                     encryption.encrypt(json.dumps(old_tokens).encode()))
    RECOVERY.active = True
    await chat("Delete my data")
    assert "resolve your payment or delivery" in await chat("", RECOVERY.button)
    assert RECOVERY.order_calls == ["active orders"]

    sent = len(RECOVERY.texts)
    code = await start(client)
    await deliver(client, PHONE, code, event="wamid.privacy-reconnect")
    await deliver(client, PHONE, "Find milk", event="wamid.privacy-chat-after-delete")
    for table in ("connect_inbox", "connect_challenges", "swiggy_oauth_requests", "shopping_inbox"):
        assert await db.fetchval(f"SELECT count(*) FROM {table}") == 0

    RECOVERY.active = False
    RECOVERY.require_refresh = True
    await db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")
    await process(client)
    assert RECOVERY.refresh_count == 1
    assert RECOVERY.order_calls[-1] == "exact details"
    assert len(RECOVERY.texts) == sent
    for table in ("swiggy_connections", "shopper_deletion_pending", "connect_inbox", "connect_challenges"):
        assert await db.fetchval(f"SELECT count(*) FROM {table}") == 0


STALE_RECEIPT = PrivacyProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, STALE_RECEIPT)], indirect=True)
async def test_pending_deletion_defers_unverifiable_checkout_receipt_without_starving_recovery(local_app):
    client, db = local_app
    chat = await privacy_chat(local_app, STALE_RECEIPT)
    await db.execute(
        """
        INSERT INTO shopping_checkout_receipt
            (attempt_id, sender_hash, generation_digest, encrypted_orders, expires_at)
        SELECT gen_random_uuid(), sender_hash, $1, $2, clock_timestamp() + interval '1 hour'
        FROM swiggy_connections
        """, bytes(32), Fernet(TOKEN_KEY).encrypt(b'["provider-order-secret"]'),
    )
    await chat("Delete my data")
    assert "resolve your payment or delivery" in await chat("", STALE_RECEIPT.button)
    await db.execute("UPDATE shopper_deletion_pending SET next_check_at = clock_timestamp()")
    await process(client)
    assert await db.fetchval("SELECT next_check_at > clock_timestamp() FROM shopper_deletion_pending")
    assert await db.fetchval("SELECT count(*) FROM swiggy_connections") == 1
    assert not STALE_RECEIPT.order_calls
