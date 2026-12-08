"""Exercise the handoff over HTTP against disposable, local PostgreSQL."""

import asyncio
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio
from cryptography.fernet import Fernet

APP_SECRET = "test-app-secret"
JOB_SECRET = "local-job-secret"
PHONE = "916000000001"
TOKEN_KEY = Fernet.generate_key().decode()


@pytest_asyncio.fixture
async def local_app(request: pytest.FixtureRequest):
    from grocer_backend.app import Settings, create_app

    dsn = os.environ["GROCER_CONNECT_TEST_DSN"]
    target = urlsplit(dsn)
    assert target.hostname == "127.0.0.1" and target.path == "/grocer_connect_test"
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=4)
    schema = f"test_{uuid4().hex}"
    try:
        async with pool.acquire() as connection:
            await connection.execute(f"CREATE SCHEMA {schema}")
            await connection.execute(f"SET search_path TO {schema}")
            ddl = Path("db/local-connect.sql").read_text(encoding="utf-8")
            await connection.execute(ddl)
        app_pool = await asyncpg.create_pool(
            dsn, min_size=1, max_size=4, server_settings={"search_path": schema}
        )
        try:
            oauth_settings = (
                {"swiggy_client_id": "local-swiggy-client"} if getattr(request, "param", False)
                else {}
            )
            handler = getattr(request, "param", None)
            if isinstance(handler, (httpx.AsyncBaseTransport, tuple)):
                oauth_settings = {
                    "swiggy_client_id": "local-swiggy-client",
                    "token_encryption_key": TOKEN_KEY,
                    "whatsapp_access_token": "local-meta-token",
                    "whatsapp_phone_number_id": "123456789",
                }
            if getattr(handler, "run_after_webhook", False):
                oauth_settings["process_connect_after_webhook"] = True
            if isinstance(handler, tuple):
                token_handler, message_transport = handler
            elif isinstance(handler, httpx.AsyncBaseTransport):
                token_handler, message_transport = None, handler
            else:
                token_handler, message_transport = handler, None
            if callable(token_handler):
                oauth_settings["token_encryption_key"] = TOKEN_KEY
            app = create_app(
                Settings(
                    whatsapp_number="15550000000",
                    app_secret=APP_SECRET,
                    connect_secret="local-connect-signing-secret",
                    job_secret=JOB_SECRET,
                    verify_token="local-webhook-verification",
                    **oauth_settings,
                ),
                app_pool,
                whatsapp_transport=message_transport,
                token_transport=httpx.MockTransport(token_handler) if callable(token_handler) else None,
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as session:
                yield session, app_pool
        finally:
            await app_pool.close()
    finally:
        async with pool.acquire() as connection:
            await connection.execute(f"DROP SCHEMA {schema} CASCADE")
        await pool.close()


async def start(client: httpx.AsyncClient) -> str:
    response = await client.post("/api/connect/start", json={"phone_number": "+" + PHONE})
    assert response.status_code == 200
    link = urlsplit(response.json()["whatsapp_url"])
    assert (link.scheme, link.netloc, link.path) == ("https", "wa.me", "/15550000000")
    return parse_qs(link.query)["text"][0]


async def deliver(
    client: httpx.AsyncClient, sender: str, text: str, *, event: str = "wamid.local"
) -> httpx.Response:
    value = {"metadata": {"phone_number_id": "123456789"}, "messages": [{"id": event, "from": sender, "type": "text", "text": {"body": text}}]}
    payload = {"object": "whatsapp_business_account", "entry": [{"changes": [{"value": value}]}]}
    raw = json.dumps(payload).encode()
    digest = hmac.new(APP_SECRET.encode(), raw, hashlib.sha256).hexdigest()
    return await client.post(
        "/api/whatsapp/webhook", content=raw, headers={"X-Hub-Signature-256": f"sha256={digest}"}
    )


async def process(client: httpx.AsyncClient) -> dict[str, int]:
    result = await client.post(
        "/internal/connect/process", headers={"Authorization": f"Bearer {JOB_SECRET}"}
    )
    assert result.status_code == 200
    return result.json()


@pytest.mark.asyncio
async def test_right_whatsapp_sender_completes_local_handoff(client: httpx.AsyncClient):
    command = await start(client)
    assert command.startswith("connect ")
    assert PHONE not in command
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert await process(client) == {"verified": 1, "rejected": 0}


@pytest_asyncio.fixture
async def client(local_app):
    session, _pool = local_app
    return session


@pytest_asyncio.fixture
async def expire_challenges(local_app):
    _session, pool = local_app

    async def expire() -> None:
        await pool.execute("UPDATE connect_challenges SET expires_at = now() - interval '1 second'")

    return expire



@pytest.mark.asyncio
async def test_other_sender_cannot_consume_the_shoppers_code(client: httpx.AsyncClient):
    command = await start(client)
    assert (await deliver(client, "916000000002", command, event="wamid.other")).status_code == 200
    assert await process(client) == {"verified": 0, "rejected": 1}
    assert (await deliver(client, PHONE, command, event="wamid.right")).status_code == 200
    assert await process(client) == {"verified": 1, "rejected": 0}


@pytest.mark.asyncio
async def test_repeat_delivery_and_second_message_cannot_verify_twice(client: httpx.AsyncClient):
    command = await start(client)
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert await process(client) == {"verified": 1, "rejected": 0}
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert await process(client) == {"verified": 0, "rejected": 0}
    assert (await deliver(client, PHONE, command, event="wamid.again")).status_code == 200
    assert await process(client) == {"verified": 0, "rejected": 1}


@pytest.mark.asyncio
async def test_expired_code_cannot_verify(client: httpx.AsyncClient, expire_challenges):
    command = await start(client)
    await expire_challenges()
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert await process(client) == {"verified": 0, "rejected": 1}


@pytest.mark.asyncio
async def test_unsigned_webhook_and_worker_are_rejected(client: httpx.AsyncClient):
    webhook = await client.post("/api/whatsapp/webhook", json={"entry": []})
    worker = await client.post("/internal/connect/process")
    assert webhook.status_code == worker.status_code == 403


@pytest.mark.asyncio
async def test_landing_serves_connect_form_and_assets(client: httpx.AsyncClient):
    page = await client.get("/")
    assert page.status_code == 200
    assert 'id="connect-form"' in page.text
    for asset in ("/assets/connect.css", "/assets/connect.js"):
        assert asset in page.text
        assert (await client.get(asset)).status_code == 200



@pytest.mark.asyncio
async def test_timely_message_remains_valid_if_worker_runs_late(local_app):
    client, pool = local_app
    command = await start(client)
    assert (await deliver(client, PHONE, command)).status_code == 200
    # Advance the receipt and expiry fixtures relative to the worker's clock.
    await pool.execute("UPDATE connect_inbox SET received_at = now() - interval '2 seconds'")
    await pool.execute("UPDATE connect_challenges SET expires_at = now() - interval '1 second'")
    assert await process(client) == {"verified": 1, "rejected": 0}


@pytest.mark.asyncio
async def test_two_workers_cannot_verify_the_same_code_twice(client: httpx.AsyncClient):
    command = await start(client)
    assert (await deliver(client, PHONE, command, event="wamid.first")).status_code == 200
    assert (await deliver(client, PHONE, command, event="wamid.second")).status_code == 200
    results = await asyncio.gather(process(client), process(client))
    assert sum(result["verified"] for result in results) == 1
    assert sum(result["rejected"] for result in results) == 1


@pytest.mark.asyncio
async def test_invalid_phone_is_rejected_at_the_web_interface(client: httpx.AsyncClient):
    result = await client.post("/api/connect/start", json={"phone_number": "+910000000001"})
    assert result.status_code == 422



@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [True], indirect=True)
async def test_only_verified_handoff_prepares_a_swiggy_sign_in_link(client):
    command = await start(client)
    assert (await deliver(client, "916000000002", command, event="wamid.other")).status_code == 200
    assert await process(client) == {"verified": 0, "rejected": 1}
    assert (await deliver(client, PHONE, command, event="wamid.right")).status_code == 200
    result = await process(client)
    assert result["verified"] == 1
    [url] = result["sign_in_links"]
    parsed = urlsplit(url)
    assert (parsed.scheme, parsed.netloc, parsed.path) == (
        "https", "mcp.swiggy.com", "/auth/authorize"
    )
    query = parse_qs(parsed.query)
    assert query["client_id"] == ["local-swiggy-client"]
    assert query["response_type"] == ["code"]
    assert query["redirect_uri"] == ["https://grocerr.vercel.app/"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["mcp:tools"]
    assert len(query["state"][0]) == len(query["code_challenge"][0]) == 43
    assert PHONE not in url
    assert "code_verifier" not in query
    assert await process(client) == {"verified": 0, "rejected": 0}



def exchange(request: httpx.Request) -> httpx.Response:
    assert str(request.url) == "https://mcp.swiggy.com/auth/token"
    payload = json.loads(request.content)
    if payload["code"] == "timeout":
        raise httpx.ReadTimeout("private provider detail", request=request)
    return httpx.Response(200, json={
        "access_token": "synthetic-access",
        "refresh_token": "synthetic-refresh",
        "token_type": "Bearer",
        "expires_in": 432000,
    })


async def ready_callback(client: httpx.AsyncClient, *, event: str = "wamid.callback"):
    command = await start(client)
    assert (await deliver(client, PHONE, command, event=event)).status_code == 200
    result = await process(client)
    [url] = result["sign_in_links"]
    return {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [exchange], indirect=True)
async def test_callback_encrypts_credentials_and_accepts_state_once(local_app, monkeypatch):
    client, pool = local_app
    link = await ready_callback(client)
    wrong = await client.get("/", params={"state": "A" * 43, "code": "wrong"})
    assert wrong.status_code == 400
    params = {"state": link["state"], "code": "valid"}
    original = httpx.MockTransport.handle_async_request
    calls = []

    async def check_exchange(transport, request):
        payload = json.loads(request.content)
        verifier_hash = hashlib.sha256(payload["code_verifier"].encode()).digest()
        assert base64.urlsafe_b64encode(verifier_hash).rstrip(b"=").decode() == link["code_challenge"]
        assert payload["redirect_uri"] == link["redirect_uri"]
        calls.append(payload["code"])
        return await original(transport, request)

    monkeypatch.setattr(httpx.MockTransport, "handle_async_request", check_exchange)
    responses = await asyncio.gather(client.get("/", params=params), client.get("/", params=params))
    assert sorted(response.status_code for response in responses) == [200, 400]
    assert calls == ["valid"]
    ciphertext = await pool.fetchval("SELECT encrypted_tokens FROM swiggy_connections")
    assert b"synthetic-access" not in ciphertext
    assert json.loads(Fernet(TOKEN_KEY.encode()).decrypt(ciphertext))["access_token"] == (
        "synthetic-access"
    )
    assert all(response.headers["cache-control"] == "no-store" for response in responses)
    assert all("synthetic-access" not in response.text for response in responses)


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [exchange], indirect=True)
async def test_timed_out_exchange_requires_fresh_sign_in(local_app):
    client, pool = local_app
    link = await ready_callback(client)
    params = {"state": link["state"], "code": "timeout"}
    response = await client.get("/", params=params)
    assert response.status_code == 502
    assert "private provider detail" not in response.text
    assert (await client.get("/", params=params)).status_code == 400
    assert await pool.fetchval("SELECT count(*) FROM swiggy_connections") == 0

    fresh = await ready_callback(client, event="wamid.fresh")
    assert (await client.get("/", params={"state": fresh["state"], "code": "ok"})).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [exchange], indirect=True)
async def test_replaced_and_expired_requests_cannot_connect(local_app):
    client, pool = local_app
    old = await ready_callback(client)
    current = await ready_callback(client, event="wamid.replacement")
    assert (await client.get("/", params={"state": old["state"], "code": "ok"})).status_code == 400
    await pool.execute("UPDATE swiggy_oauth_requests SET expires_at = now() - interval '1 second'")
    result = await client.get("/", params={"state": current["state"], "code": "ok"})
    assert result.status_code == 400
    assert await pool.fetchval("SELECT count(*) FROM swiggy_connections") == 0


async def wa_send(request: httpx.Request) -> httpx.Response:
    assert request.url.host == "graph.facebook.com"
    assert request.url.path.endswith("/123456789/messages")
    assert request.headers["Authorization"] == "Bearer local-meta-token"
    message = json.loads(request.content)
    assert message["to"] == PHONE
    assert message["text"]["preview_url"] is False
    assert "https://mcp.swiggy.com/auth/authorize?" in message["text"]["body"]
    return httpx.Response(200, json={"messages": [{"id": "wamid.outbound"}]})


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [httpx.MockTransport(wa_send)], indirect=True)
async def test_verified_sender_receives_one_whatsapp_link(local_app):
    client, _pool = local_app
    command = await start(client)
    assert (await deliver(client, "916000000002", command, event="wamid.wrong")).status_code == 200
    wrong = await process(client)
    assert wrong["sent"] == 0
    assert (await deliver(client, PHONE, command)).status_code == 200
    results = await asyncio.gather(process(client), process(client))
    assert sum(result["sent"] for result in results) == 1
    assert all("sign_in_links" not in result for result in results)
    assert (await process(client))["sent"] == 0



class RecordWhatsApp(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.texts = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        assert message["to"] == PHONE
        self.texts.append(message["text"]["body"])
        if len(self.texts) == 2:
            raise httpx.ReadTimeout("provider may have accepted confirmation", request=request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.reply"}]})


RECORDED_WHATSAPP = RecordWhatsApp()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, RECORDED_WHATSAPP)], indirect=True)
async def test_confirmation_is_queued_after_callback_and_timeout_is_not_resent(local_app):
    client, _pool = local_app
    command = await start(client)
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert (await process(client))["sent"] == 1
    [message] = RECORDED_WHATSAPP.texts
    [state] = parse_qs(urlsplit(message.split()[-1]).query)["state"]
    assert (await process(client))["sent"] == 0

    callback = await client.get("/", params={"state": state, "code": "valid"})
    assert callback.status_code == 200
    assert "Swiggy is connected." in callback.text
    assert (await process(client))["unconfirmed"] == 1
    assert RECORDED_WHATSAPP.texts[1].startswith("Swiggy is connected.")
    assert (await process(client))["unconfirmed"] == 0
    assert len(RECORDED_WHATSAPP.texts) == 2



class ImmediateWhatsApp(httpx.MockTransport):
    run_after_webhook = True


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [ImmediateWhatsApp(wa_send)], indirect=True)
async def test_preview_webhook_wakes_the_worker(local_app):
    client, pool = local_app
    command = await start(client)
    assert (await deliver(client, PHONE, command)).status_code == 200
    assert await pool.fetchval("SELECT outcome FROM connect_outbound") == "sent"
    assert (await process(client))["sent"] == 0
