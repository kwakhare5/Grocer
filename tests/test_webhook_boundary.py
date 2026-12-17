import asyncio
import hashlib
import hmac
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient


def test_signed_webhook_queues_deduplicated_messages_in_order() -> None:
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue
    from app.webhook import create_webhook_router
    from app.whatsapp_intake import WhatsAppIntake

    async def scenario() -> None:
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(Path("migrations/011_durable_queue.sql").read_text())
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            prefix = str(uuid4())
            app = FastAPI()
            app.include_router(
                create_webhook_router(
                    "synthetic-secret", "synthetic-token", WhatsAppIntake(queue, "123456")
                )
            )
            event = {
                "object": "whatsapp_business_account",
                "entry": [{
                    "id": "synthetic-account",
                    "changes": [{
                        "field": "messages",
                        "value": {
                            "messaging_product": "whatsapp",
                        "metadata": {"phone_number_id": "123456"},
                            "messages": [
                                {"id": prefix + "event-1", "from": "synthetic-shopper", "timestamp": "1",
                                 "type": "text", "text": {"body": "milk"}},
                                {"id": prefix + "event-2", "from": "synthetic-shopper", "timestamp": "2",
                                 "type": "text", "text": {"body": "bread"}},
                            ],
                        },
                    }],
                }],
            }
            body = json.dumps(event).encode()
            signature = hmac.new(b"synthetic-secret", body, hashlib.sha256).hexdigest()
            headers = {"X-Hub-Signature-256": "sha256=" + signature}
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                verify = await client.get("/webhook", params={
                    "hub.mode": "subscribe", "hub.verify_token": "synthetic-token",
                    "hub.challenge": "synthetic-challenge",
                })
                assert verify.text == "synthetic-challenge"
                assert (await client.post("/webhook", content=body, headers=headers)).status_code == 200
                assert (await client.post("/webhook", content=body, headers=headers)).status_code == 200
                assert (await client.post("/webhook", content=body, headers={
                    "X-Hub-Signature-256": "sha256=" + "0" * 64
                })).status_code == 401
                invalid = json.dumps({"object": "whatsapp_business_account", "entry": [
                    {"changes": [{"field": "messages", "value": {"messages": [{"id": "bad"}]}}]}
                ]}).encode()
                invalid_sig = hmac.new(b"synthetic-secret", invalid, hashlib.sha256).hexdigest()
                assert (await client.post("/webhook", content=invalid, headers={
                    "X-Hub-Signature-256": "sha256=" + invalid_sig
                })).status_code == 400
                event["entry"][0]["changes"][0]["value"]["messages"].append({
                    "id": prefix + "event-3", "from": "synthetic-shopper",
                    "type": "image", "image": {"id": "synthetic-media"},
                })
                event["entry"][0]["changes"][0]["value"]["messages"].append({
                    "id": prefix + "event-4", "from": "synthetic-shopper",
                    "type": "location", "location": {"latitude": 0.0, "longitude": 0.0},
                })
                event["entry"][0]["changes"][0]["value"]["messages"].append({
                    "id": prefix + "event-5", "from": "synthetic-shopper",
                    "type": "unsupported",
                    "errors": [{"code": 131051, "title": "Unsupported message type"}],
                })
                unsupported = json.dumps(event).encode()
                unsupported_sig = hmac.new(
                    b"synthetic-secret", unsupported, hashlib.sha256
                ).hexdigest()
                assert (await client.post("/webhook", content=unsupported, headers={
                    "X-Hub-Signature-256": "sha256=" + unsupported_sig
                })).status_code == 200
                value = event["entry"][0]["changes"][0]["value"]
                value["metadata"]["phone_number_id"] = "999999"
                value["messages"][0]["id"] = prefix + "wrong-destination"
                wrong = json.dumps(event).encode()
                wrong_sig = hmac.new(b"synthetic-secret", wrong, hashlib.sha256).hexdigest()
                assert (await client.post("/webhook", content=wrong, headers={
                    "X-Hub-Signature-256": "sha256=" + wrong_sig
                })).status_code == 400
                wrong_change = event["entry"][0]["changes"][0]
                good_change = json.loads(json.dumps(wrong_change))
                good_change["value"]["metadata"]["phone_number_id"] = "123456"
                good_change["value"]["messages"][0]["id"] = prefix + "mixed-destination"
                event["entry"][0]["changes"].insert(0, good_change)
                mixed = json.dumps(event).encode()
                mixed_sig = hmac.new(b"synthetic-secret", mixed, hashlib.sha256).hexdigest()
                assert (await client.post("/webhook", content=mixed, headers={
                    "X-Hub-Signature-256": "sha256=" + mixed_sig
                })).status_code == 400
            first = await queue.claim()
            assert first is not None and first.event_id == prefix + "event-1"
            assert first.payload == {"type": "text", "text": {"body": "milk"}}
            assert await queue.claim() is None
            assert await queue.complete(first)
            second = await queue.claim()
            assert second is not None and second.event_id == prefix + "event-2"
            assert second.payload == {"type": "text", "text": {"body": "bread"}}
            assert await queue.complete(second)
            third = await queue.claim()
            assert third is not None and third.event_id == prefix + "event-3"
            assert third.payload == {"type": "unsupported", "original_type": "image"}
            assert await queue.complete(third)
            fourth = await queue.claim()
            assert fourth is not None and fourth.event_id == prefix + "event-4"
            assert fourth.payload == {"type": "unsupported", "original_type": "location"}
            assert await queue.complete(fourth)
            fifth = await queue.claim()
            assert fifth is not None and fifth.event_id == prefix + "event-5"
            assert fifth.payload == {"type": "unsupported", "original_type": "unsupported"}
            assert await queue.complete(fifth)
            assert await queue.claim() is None
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_mixed_status_contextual_text_and_button_reply() -> None:
    if "TEST_DATABASE_URL" not in os.environ:
        pytest.skip("TEST_DATABASE_URL must point to a disposable PostgreSQL database")

    import asyncpg

    from app.queue import WorkQueue
    from app.webhook import create_webhook_router
    from app.whatsapp_intake import WhatsAppIntake

    async def scenario() -> None:
        pool = await asyncpg.create_pool(os.environ["TEST_DATABASE_URL"])
        try:
            async with pool.acquire() as connection:
                await connection.execute(Path("migrations/011_durable_queue.sql").read_text())
            queue = WorkQueue(pool, b"synthetic-test-key-32-bytes-long!!")
            app = FastAPI()
            app.include_router(
                create_webhook_router(
                    "synthetic-secret", "synthetic-token", WhatsAppIntake(queue, "123456")
                )
            )
            prefix = str(uuid4())
            payload = {
                "object": "whatsapp_business_account",
                "entry": [{"changes": [{"field": "messages", "value": {
                    "messaging_product": "whatsapp",
                    "metadata": {"phone_number_id": "123456"},
                    "statuses": [{"id": prefix + "outbound", "status": "delivered",
                                  "timestamp": "123", "recipient_id": "synthetic-shopper"}],
                    "messages": [
                        {"id": prefix + "text", "from": "synthetic-shopper", "type": "text",
                         "context": {"from": "synthetic-shopper", "id": "original-message"},
                         "text": {"body": "yes"}},
                        {"id": prefix + "button", "from": "synthetic-shopper",
                         "context": {"from": "synthetic-shopper", "id": "original-message"},
                         "type": "interactive", "interactive": {"type": "button_reply",
                             "button_reply": {"id": "synthetic-button", "title": "Yes"}}},
                    ],
                }}]}],
            }
            raw = json.dumps(payload).encode()
            signature = hmac.new(b"synthetic-secret", raw, hashlib.sha256).hexdigest()
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/webhook", content=raw, headers={
                    "X-Hub-Signature-256": "sha256=" + signature,
                })
                assert response.status_code == 200
                value = payload["entry"][0]["changes"][0]["value"]
                value["messages"] = []
                status_body = json.dumps(payload).encode()
                status_signature = hmac.new(
                    b"synthetic-secret", status_body, hashlib.sha256
                ).hexdigest()
                assert (await client.post("/webhook", content=status_body, headers={
                    "X-Hub-Signature-256": "sha256=" + status_signature,
                })).status_code == 200
                value["messages"] = [
                    {"id": prefix + "uncommitted", "from": "synthetic-shopper",
                     "type": "text", "text": {"body": "hello"}},
                    {"id": prefix + "bad-button", "from": "synthetic-shopper",
                     "type": "interactive", "interactive": {"type": "button_reply",
                         "button_reply": {"id": "synthetic-button"}}},
                ]
                invalid_body = json.dumps(payload).encode()
                invalid_signature = hmac.new(
                    b"synthetic-secret", invalid_body, hashlib.sha256
                ).hexdigest()
                assert (await client.post("/webhook", content=invalid_body, headers={
                    "X-Hub-Signature-256": "sha256=" + invalid_signature,
                })).status_code == 400
                value["messages"][1] = {
                    "id": prefix + "bad-media", "from": "synthetic-shopper",
                    "type": "image", "image": {},
                }
                invalid_media = json.dumps(payload).encode()
                invalid_media_sig = hmac.new(
                    b"synthetic-secret", invalid_media, hashlib.sha256
                ).hexdigest()
                assert (await client.post("/webhook", content=invalid_media, headers={
                    "X-Hub-Signature-256": "sha256=" + invalid_media_sig,
                })).status_code == 400
            text = await queue.claim()
            assert text is not None and text.event_id == prefix + "text"
            assert text.payload == {"type": "text", "text": {"body": "yes"},
                                    "context": {"id": "original-message"}}
            assert await queue.complete(text)
            button = await queue.claim()
            assert button is not None and button.event_id == prefix + "button"
            assert button.payload == {"type": "interactive", "interactive": {
                "type": "button_reply", "button_reply": {"id": "synthetic-button"}},
                "context": {"id": "original-message"}}
            assert await queue.complete(button)
            assert await queue.claim() is None
        finally:
            await pool.close()

    asyncio.run(scenario())
