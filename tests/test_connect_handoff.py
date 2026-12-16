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
from test_scheduled_recovery import BODY, CURRENT, DESTINATION, HOST, NEXT, signature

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
            address_transport = getattr(message_transport, "address_transport", None)
            intent_transport = getattr(message_transport, "intent_transport", None)
            if intent_transport is not None:
                oauth_settings["groq_api_key"] = "local-groq-key"
            if address_transport is not None:
                await app_pool.execute(Path("db/local-shopping.sql").read_text(encoding="utf-8"))
            if getattr(message_transport, "cart_writes_enabled", False):
                await app_pool.execute(Path("db/local-cart-claims.sql").read_text(encoding="utf-8"))
            if getattr(message_transport, "address_writes_enabled", False):
                await app_pool.execute(Path("db/local-address-claims.sql").read_text(encoding="utf-8"))
            shared_route = getattr(message_transport, "shared_shopping_enabled", False)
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
                whatsapp_transport=(
                    httpx.MockTransport(message_transport.handle_async_request)
                    if shared_route is not False else message_transport
                ),
                checkout_simulation=getattr(message_transport, "checkout_simulation", False),
                cart_writes_enabled=getattr(message_transport, "cart_writes_enabled", False),
                **({"shared_shopping_enabled": shared_route} if shared_route is not None else {}),
                address_writes_enabled=getattr(message_transport, "address_writes_enabled", False),
                **({"address_transport": address_transport} if address_transport else {}),
                **({"groq_transport": intent_transport} if intent_transport else {}),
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
    client: httpx.AsyncClient, sender: str, text: str, *, event: str = "wamid.local",
    phone_number_id: str = "123456789", button: str | None = None,
) -> httpx.Response:
    value = {"metadata": {"phone_number_id": phone_number_id}, "messages": [{"id": event, "from": sender, "type": "text", "text": {"body": text}}]}
    if button:
        value["messages"] = [{"id": event, "from": sender, "type": "interactive",
                              "interactive": {"type": "button_reply", "button_reply": {"id": button}}}]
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

@pytest.mark.asyncio
async def test_local_shopping_storage_scopes_state_and_deduplicates_events(local_app):
    _, pool = local_app
    await pool.execute(Path("db/local-shopping.sql").read_text(encoding="utf-8"))
    sender = bytes.fromhex("11" * 32)
    other_sender = bytes.fromhex("22" * 32)
    key = Fernet(TOKEN_KEY.encode())
    default = key.encrypt(b"synthetic-address-id")
    message = key.encrypt(b"find milk")

    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await pool.execute(
            "INSERT INTO shopping_state (sender_hash, encrypted_default_address) VALUES ($1, $2)",
            sender, default,
        )

    await pool.executemany(
        "INSERT INTO swiggy_connections VALUES ($1, $2, now() + interval '1 hour')",
        [(sender, key.encrypt(b"local-demo-token")), (other_sender, key.encrypt(b"local-demo-token"))],
    )
    await pool.execute(
        "INSERT INTO shopping_state (sender_hash, encrypted_default_address) VALUES ($1, $2)",
        sender, default,
    )
    stored = await pool.fetchval(
        "SELECT encrypted_default_address FROM shopping_state WHERE sender_hash = $1", sender,
    )
    assert stored != b"synthetic-address-id"
    assert key.decrypt(stored) == b"synthetic-address-id"
    assert await pool.fetchval(
        "SELECT encrypted_default_address FROM shopping_state WHERE sender_hash = $1", other_sender,
    ) is None

    await pool.execute(
        """
        UPDATE shopping_state SET encrypted_session = $2, session_saved_at = now(),
            session_expires_at = now() + interval '24 hours' WHERE sender_hash = $1
        """,
        sender, key.encrypt(b"one-time-address-id"),
    )
    assert await pool.fetchval(
        "SELECT encrypted_default_address FROM shopping_state WHERE sender_hash = $1", sender,
    ) == default

    with pytest.raises(asyncpg.CheckViolationError):
        await pool.execute(
            "UPDATE shopping_state SET session_expires_at = now() + interval '25 hours'"
        )

    insert = """
        INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message)
        VALUES ($1, $2, $3) ON CONFLICT (event_id) DO NOTHING RETURNING received_at, expires_at
    """
    first = await pool.fetchrow(insert, "wamid.synthetic", sender, message)
    assert (first["expires_at"] - first["received_at"]).total_seconds() == 86400
    assert await pool.fetchrow(insert, "wamid.synthetic", sender, message) is None

    with pytest.raises(asyncpg.CheckViolationError):
        await pool.execute(
            """
            INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message, expires_at)
            VALUES ($1, $2, $3, now() + interval '25 hours')
            """,
            "wamid.too-long", sender, message,
        )

    await pool.execute("DELETE FROM swiggy_connections WHERE sender_hash = $1", sender)
    assert await pool.fetchval("SELECT count(*) FROM shopping_state") == 0
    assert await pool.fetchval("SELECT count(*) FROM shopping_inbox") == 0
    assert await pool.fetchval(
        "SELECT count(*) FROM swiggy_connections WHERE sender_hash = $1", other_sender,
    ) == 1


class AddressPreview(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.texts: list[str] = []
        self.saved = [("home-id", "Home"), ("work-id", "Work")]
        self.calls: list[str] = []
        self.address_status = 200
        self.product_status = 200
        self.search_calls: list[tuple[str, str]] = []
        self.address_transport = httpx.MockTransport(self.get_addresses)

    def get_addresses(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://mcp.swiggy.com/auth/token":
            self.calls.append("refresh")
            assert json.loads(request.content) == {
                "grant_type": "refresh_token",
                "refresh_token": "synthetic-refresh",
            }
            return httpx.Response(200, json={
                "access_token": "refreshed-access",
                "refresh_token": "rotated-refresh",
                "token_type": "Bearer",
                "expires_in": 3600,
            })
        assert str(request.url) == "https://mcp.swiggy.com/im"
        self.calls.append(request.headers["Authorization"])
        if self.address_status != 200:
            return httpx.Response(self.address_status, json={"providerDetail": "private failure"})
        if self.calls[-1] == "Bearer synthetic-access" and "refresh" not in self.calls:
            return httpx.Response(401)
        assert self.calls[-1] == "Bearer refreshed-access"
        body = json.loads(request.content)
        assert body["method"] == "tools/call"
        if body["params"]["name"] == "search_products":
            return self.search_products(body["params"]["arguments"])
        assert body["params"]["name"] == "get_addresses"
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
            "structuredContent": {"success": True, "data": {
                "addresses": [
                    {"id": address_id, "addressLine": "private test street", "addressTag": label}
                    for address_id, label in self.saved
                ],
                "pagination": {"total": len(self.saved), "hasMore": False},
            }},
        }})

    def search_products(self, args: dict[str, str]) -> httpx.Response:
        address, query = args["addressId"], args["query"]
        assert address in {"home-id", "work-id"}
        self.search_calls.append((address, query))
        if self.product_status != 200:
            return httpx.Response(self.product_status, json={"detail": "private stock system failure"})

        def product(name: str, sku: str, pack: str, price: int, available: bool = True):
            return {"displayName": name, "brand": "Farm", "inStock": available, "isAvail": True,
                    "variations": [{"spinId": "spin-" + sku, "skuId": sku, "quantityDescription": pack,
                                    "displayName": name, "price": {"offerPrice": price},
                                    "isInStockAndAvailable": available}]}

        products = []
        if query.startswith("milk"):
            products = [product("Milk", "milk-1", "1 L", 60 if address == "home-id" else 65),
                        product("Milk", "milk-500", "500 ml", 35)]
        if query == "eggs":
            products = [product("Eggs", "eggs-6", "6 pcs", 80, available=address == "home-id"),
                        product("Eggs", "eggs-12", "12 pcs", 150)]
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
            "structuredContent": {"success": True, "data": {"products": products, "nextOffset": ""}},
        }})

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["to"] == PHONE
        if payload["type"] == "interactive":
            self.button = payload["interactive"]["action"]["buttons"][0]["reply"]["id"]
            self.texts.append(payload["interactive"]["body"]["text"])
            assert self.button not in self.texts[-1]
        else:
            self.texts.append(payload["text"]["body"])
        return httpx.Response(200, json={"messages": [{"id": "wamid.ack"}]})


ADDRESS_PREVIEW = AddressPreview()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, ADDRESS_PREVIEW)], indirect=True)
async def test_saved_address_through_signed_whatsapp_and_worker(local_app):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(ADDRESS_PREVIEW.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(message: str, event: str) -> str:
        assert (await deliver(client, PHONE, message, event=event)).status_code == 200
        await process(client)
        return ADDRESS_PREVIEW.texts[-1]

    choices = await chat("address", "wamid.options")
    assert "1. Home" in choices and "2. Work" in choices
    assert ADDRESS_PREVIEW.calls == ["Bearer synthetic-access", "refresh", "Bearer refreshed-access"]
    assert "private test street" not in choices
    assert "default is Home" in await chat("1", "wamid.home")
    count = len(ADDRESS_PREVIEW.texts)
    await chat("1", "wamid.home")
    assert len(ADDRESS_PREVIEW.texts) == count
    assert "Using Home" in await chat("address", "wamid.return")
    ADDRESS_PREVIEW.address_status = 429
    try:
        failure = await chat("address", "wamid.provider-busy")
        assert "couldn’t check your saved addresses" in failure
        assert "private failure" not in failure
    finally:
        ADDRESS_PREVIEW.address_status = 200
    assert "Using Home" in await chat("address", "wamid.after-failure")
    assert "2. Work" in await chat("change address", "wamid.change")
    assert "Using Work for this shop" in await chat("2", "wamid.work")
    assert "Using Work" in await chat("address", "wamid.active")
    await pool.execute(
        """
        UPDATE shopping_state SET session_saved_at = now() - interval '2 hours',
            session_expires_at = now() - interval '1 hour'
        """
    )
    await pool.execute(
        """
        UPDATE shopping_inbox SET received_at = now() - interval '2 hours',
            expires_at = now() - interval '1 hour' WHERE event_id = 'wamid.work'
        """
    )
    assert "Using Home" in await chat("address", "wamid.expired")
    assert await pool.fetchval("SELECT encrypted_session FROM shopping_state") is None
    assert not await pool.fetchval("SELECT true FROM shopping_inbox WHERE event_id = 'wamid.work'")
    ADDRESS_PREVIEW.saved = []
    assert "add a delivery address in Swiggy" in await chat("address", "wamid.no-address")
    ADDRESS_PREVIEW.saved = [("other-id", "Other")]
    assert "Using Other" in await chat("address", "wamid.only-address")

class ShoppingConversationPreview(AddressPreview):
    def __init__(self) -> None:
        super().__init__()
        self.intent_messages: list[str] = []
        self.intent_transport = httpx.MockTransport(self.classify)

    def classify(self, request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer local-groq-key"
        payload = json.loads(request.content)
        assert payload["model"] == "openai/gpt-oss-120b"
        assert payload["response_format"]["json_schema"]["strict"] is True
        [customer_text] = [item["content"] for item in payload["messages"] if item["role"] == "user"]
        assert self.saved[0][0] not in customer_text
        self.intent_messages.append(customer_text)
        if customer_text in {"milk", "I want milk"}:
            intent = {"action": "search", "query": "milk"}
        elif customer_text == "Could you see if eggs are available for breakfast?":
            intent = {"action": "search", "query": "eggs"}
        else:
            intent = {"action": "cancel_order", "query": None}
        assert payload["response_format"]["json_schema"]["name"] == "conversation_plan"
        plan = {"groups": [{"dependent": False, "conditions": [], "actions": [
            {"kind": intent["action"], "reference": intent["query"], "quantity": None}]}], "question": None}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(plan)}}]})


PRODUCT_PREVIEW = ShoppingConversationPreview()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PRODUCT_PREVIEW)], indirect=True)
async def test_search_resumes_after_selection_and_rechecks_exact_packs(local_app):
    client, _ = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(PRODUCT_PREVIEW.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(message: str) -> str:
        count = len(PRODUCT_PREVIEW.texts)
        assert (await deliver(client, PHONE, message, event=f"wamid.search-{count}")).status_code == 200
        await process(client)
        assert len(PRODUCT_PREVIEW.texts) == count + 1
        return PRODUCT_PREVIEW.texts[-1]

    assert "What product" in await chat("find")
    assert "1. Home" in await chat("find milk")
    assert PRODUCT_PREVIEW.search_calls == []
    first = await chat("1")
    assert all(value in first for value in ("Home", "Farm", "Milk", "1 L", "₹60"))
    assert "₹60" in await chat("milk")
    assert "₹60" in await chat("I want milk")
    assert PRODUCT_PREVIEW.intent_messages == ["milk", "I want milk"]
    search_count = len(PRODUCT_PREVIEW.search_calls)
    assert "080-67466729" in await chat("I want to cancel my milk order")
    assert len(PRODUCT_PREVIEW.search_calls) == search_count
    intent_count = len(PRODUCT_PREVIEW.intent_messages)
    assert (await deliver(client, PHONE, "My OTP is 123456", event="wamid.private")).status_code == 200
    await process(client)
    assert len(PRODUCT_PREVIEW.intent_messages) == intent_count
    assert "500 ml" in await chat("more options")
    assert "on your list" in await chat("keep")
    assert "6 pcs" in await chat("Could you see if eggs are available for breakfast?")
    assert PRODUCT_PREVIEW.intent_messages[-1] == "Could you see if eggs are available for breakfast?"
    assert "on your list" in await chat("keep")

    alternative = await chat("find milk 2 L")
    assert "alternative" in alternative.lower() and "1 L" in alternative
    assert "No available match" in await chat("find dragonfruit")
    PRODUCT_PREVIEW.product_status = 429
    try:
        failure = await chat("find milk")
        assert "couldn’t check stock or prices" in failure
        assert "private stock" not in failure
    finally:
        PRODUCT_PREVIEW.product_status = 200
    assert "2. Work" in await chat("Change Address")
    PRODUCT_PREVIEW.product_status = 429
    try:
        uncertain = await chat("Use 2")
        assert "Using Work" in uncertain and "couldn’t recheck" in uncertain
        assert "unavailable here" not in uncertain
    finally:
        PRODUCT_PREVIEW.product_status = 200
    recheck = await chat("address")
    assert all(value in recheck for value in ("Work", "Milk", "₹60", "₹65", "Eggs", "unavailable"))
    assert "12 pcs" not in recheck
    assert "What product should I look for?" in await chat("keep 1")
    assert ("work-id", "milk") in PRODUCT_PREVIEW.search_calls
    assert ("work-id", "eggs") in PRODUCT_PREVIEW.search_calls
    assert "Work" in await chat("change address")
    back = await chat("1")
    assert "available again" in back

@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, AddressPreview())], indirect=True)
async def test_native_preview_admits_only_test_sender_and_shopper(local_app):
    from grocer_backend.app import Settings, create_app

    _, pool = local_app
    other = "916000000002"
    settings = {
        "whatsapp_number": "15550000000",
        "app_secret": APP_SECRET,
        "connect_secret": "local-connect-signing-secret",
        "job_secret": JOB_SECRET,
        "verify_token": "local-webhook-verification",
        "verify_database_tls": True,
        "swiggy_client_id": "local-swiggy-client",
        "token_encryption_key": TOKEN_KEY,
        "whatsapp_access_token": "local-meta-token",
        "whatsapp_phone_number_id": "123456789",
    }

    def sender_hash(number: str) -> bytes:
        return hmac.digest(
            settings["connect_secret"].encode(), f"sender:{number}".encode(), hashlib.sha256,
        )

    encryption = Fernet(TOKEN_KEY.encode())
    await pool.executemany(
        "INSERT INTO swiggy_connections VALUES ($1, $2, now() + interval '1 hour')",
        [(sender_hash(number), encryption.encrypt(b"never used")) for number in (PHONE, other)],
    )
    await pool.execute(
        "INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message) VALUES ($1, $2, $3)",
        "wamid.older-tester", sender_hash(other), encryption.encrypt(b"never used"),
    )
    with pytest.raises(ValueError, match="one tester"):
        Settings(**settings, preview_shopping_enabled=True)
    with pytest.raises(ValueError, match="verified DB TLS"):
        Settings(
            **(settings | {"verify_database_tls": False}), preview_shopping_enabled=True,
            preview_shopper_number=PHONE,
        )

    off = create_app(Settings(**settings, preview_shopper_number=PHONE), pool)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=off), base_url="http://test") as client:
        assert (await deliver(client, PHONE, "find milk", event="wamid.disabled")).status_code == 200
    assert await pool.fetchval("SELECT count(*) FROM shopping_inbox") == 1

    on = create_app(Settings(**settings, preview_shopping_enabled=True, preview_shopper_number=PHONE), pool)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=on), base_url="http://test") as client:
        assert (await deliver(client, other, "find milk", event="wamid.other")).status_code == 200
        assert (await deliver(
            client, PHONE, "find milk", event="wamid.wrong-meta", phone_number_id="111111111",
        )).status_code == 200
        assert await process(client) == {"verified": 0, "rejected": 0, "sent": 0, "unconfirmed": 0}
        assert await pool.fetchval("SELECT count(*) FROM shopping_inbox WHERE processed_at IS NULL") == 1
        assert (await deliver(client, PHONE, "find milk", event="wamid.allowed")).status_code == 200
    assert await pool.fetchval("SELECT count(*) FROM shopping_inbox") == 2
    assert await pool.fetchval(
        "SELECT sender_hash FROM shopping_inbox WHERE event_id = 'wamid.allowed'",
    ) == sender_hash(PHONE)

    calls = []
    replies = []

    def swiggy(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["params"]["name"])
        if len(calls) == 1:
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
                "structuredContent": {
                    "addresses": [], "pagination": {"total": 0, "hasMore": False},
                },
            }})
        return httpx.Response(429, headers={"Retry-After": "120"})

    def whatsapp(request: httpx.Request) -> httpx.Response:
        replies.append(json.loads(request.content)["text"]["body"])
        return httpx.Response(200, json={"messages": [{"id": "wamid.reply"}]})

    tokens = {
        "access_token": "synthetic-access", "refresh_token": "synthetic-refresh",
        "token_type": "Bearer", "expires_in": 3600,
    }
    await pool.execute(
        "UPDATE swiggy_connections SET encrypted_tokens = $2 WHERE sender_hash = $1",
        sender_hash(PHONE), encryption.encrypt(json.dumps(tokens).encode()),
    )
    limited = create_app(
        Settings(**settings, preview_shopping_enabled=True, preview_shopper_number=PHONE),
        pool, address_transport=httpx.MockTransport(swiggy), whatsapp_transport=httpx.MockTransport(whatsapp),
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=limited), base_url="http://test") as client:
        await process(client)
        assert "add a delivery address" in replies[-1]
        assert (await deliver(client, PHONE, "address", event="wamid.immediate")).status_code == 200
        await process(client)
        assert (await deliver(client, PHONE, "address", event="wamid.too-soon")).status_code == 200
        await process(client)
    assert calls == ["get_addresses", "get_addresses"]
    assert "2 minutes" in replies[-2]
    assert "2 minutes" in replies[-1]


@pytest.mark.asyncio
async def test_scheduled_cleanup_expires_shopping_data_when_worker_is_disabled(local_app):
    client, pool = local_app
    await pool.execute(Path("db/local-shopping.sql").read_text(encoding="utf-8"))
    sender = b"synthetic-cleanup-test"
    await pool.execute(
        "INSERT INTO swiggy_connections (sender_hash, encrypted_tokens, access_expires_at) "
        "VALUES ($1, $2, now() + interval '1 hour')", sender, b"synthetic-token",
    )
    await pool.execute(
        "INSERT INTO shopping_state (sender_hash, encrypted_session, session_saved_at, session_expires_at) "
        "VALUES ($1, $2, now() - interval '2 hours', now() - interval '1 hour')",
        sender, b"synthetic-session",
    )
    await pool.execute(
        "INSERT INTO shopping_inbox (event_id, sender_hash, encrypted_message, received_at, expires_at) "
        "VALUES ('synthetic-expired', $1, $2, now() - interval '2 hours', now() - interval '1 hour')",
        sender, b"synthetic-message",
    )
    await process(client)
    assert await pool.fetchval("SELECT encrypted_session IS NULL FROM shopping_state WHERE sender_hash=$1", sender)
    assert not await pool.fetchval("SELECT true FROM shopping_inbox WHERE event_id='synthetic-expired'")


@pytest.mark.asyncio
async def test_signed_idle_recovery_scrubs_expired_claims_and_keeps_write_blocks(local_app):
    from grocer_backend.app import Settings, create_app
    from grocer_backend.scheduled_recovery import RECOVERY_PATH, QStashRecovery

    _, pool = local_app
    for name in ("local-shopping", "local-cart-claims", "local-address-claims"):
        await pool.execute(Path(f"db/{name}.sql").read_text(encoding="utf-8"))

    def unexpected_provider_call(request: httpx.Request) -> httpx.Response:
        pytest.fail(f"Idle recovery called {request.url.host}")

    transport = httpx.MockTransport(unexpected_provider_call)
    app = create_app(
        Settings(
            whatsapp_number="15550000000",
            app_secret=APP_SECRET,
            connect_secret="local-connect-signing-secret",
            job_secret=JOB_SECRET,
            verify_token="local-webhook-verification",
            verify_database_tls=True,
            swiggy_client_id="local-swiggy-client",
            token_encryption_key=TOKEN_KEY,
            whatsapp_access_token="local-meta-token",
            whatsapp_phone_number_id="123456789",
            preview_shopping_enabled=True,
            preview_shopper_number=PHONE,
            recovery=QStashRecovery(DESTINATION, CURRENT, NEXT),
        ),
        pool,
        address_transport=transport,
        token_transport=transport,
        whatsapp_transport=transport,
    )
    expired, fresh = b"expired-claim", b"fresh-claim"
    await pool.executemany(
        "INSERT INTO swiggy_connections (sender_hash, encrypted_tokens, access_expires_at) "
        "VALUES ($1, $2, now() + interval '1 hour')",
        [(expired, b"synthetic-token"), (fresh, b"synthetic-token")],
    )
    cart = "SELECT write_denied, target_digest, target_expires_at FROM shopping_cart_claim WHERE sender_hash=$1"
    address = """
        SELECT write_denied, operation, generation_digest, target_digest, line_digest, prior_matches_digest, expires_at
        FROM shopping_address_claim WHERE sender_hash=$1
    """
    await pool.execute(
        """
        INSERT INTO shopping_cart_claim (sender_hash, target_digest, target_expires_at)
        VALUES ($1, $3, now() - interval '1 minute'), ($2, $3, now() + interval '1 hour')
        """,
        expired, fresh, bytes(32),
    )
    await pool.execute(
        """
        INSERT INTO shopping_address_claim
            (sender_hash, operation, generation_digest, target_digest, line_digest, prior_matches_digest, expires_at)
        VALUES ($1, 'create', $3, $3, $3, $3, now() - interval '1 minute'),
               ($2, 'create', $3, $3, $3, $3, now() + interval '1 hour')
        """,
        expired, fresh, bytes(32),
    )
    fresh_cart = await pool.fetchrow(cart, fresh)
    fresh_address = await pool.fetchrow(address, fresh)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=HOST) as client:
        response = await client.post(RECOVERY_PATH, content=BODY, headers={"Upstash-Signature": signature()})

    assert response.status_code == 204
    assert tuple(await pool.fetchrow(cart, expired)) == (False, None, None)
    assert tuple(await pool.fetchrow(address, expired)) == (False, None, None, None, None, None, None)
    assert await pool.fetchrow(cart, fresh) == fresh_cart
    assert await pool.fetchrow(address, fresh) == fresh_address
