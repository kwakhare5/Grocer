"""Exercise cart conflict and recovery through the signed webhook and worker."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import test_connect_handoff
from cryptography.fernet import Fernet
from test_connect_handoff import (
    PHONE,
    TOKEN_KEY,
    AddressPreview,
    deliver,
    exchange,
    process,
    start,
)

local_app = test_connect_handoff.local_app


class CartProvider(AddressPreview):
    cart_writes_enabled = True

    def __init__(self):
        super().__init__()
        self.items = [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 1}]
        self.cart_calls: list[str] = []
        self.interrupt_write = False
        self.interrupt_clear = False
        self.ignore_write = False
        self.deny_write = False
        self.refuse_readback = False
        self.readback_pending = False
        self.address_transport = httpx.MockTransport(self.get_cart)

    def get_cart(self, request: httpx.Request) -> httpx.Response:
        params = json.loads(request.content).get("params")
        if params is None or params["name"] not in {"get_cart", "update_cart", "clear_cart"}:
            return self.get_addresses(request)
        name = params["name"]
        self.cart_calls.append(name)
        if name == "get_cart" and self.readback_pending:
            self.readback_pending = False
            return httpx.Response(401)
        if name == "update_cart":
            self.readback_pending = self.refuse_readback
            if self.deny_write:
                return httpx.Response(403)
            assert params["arguments"]["selectedAddressId"] == "home-id"
            if self.ignore_write:
                raise httpx.ReadTimeout("scripted timeout")
            self.items = params["arguments"]["items"]
            if self.interrupt_write:
                raise InterruptedWrite
        if name == "clear_cart":
            self.items = []
            if self.interrupt_clear:
                raise httpx.ReadTimeout("scripted timeout after clear")
        amount = sum(item["quantity"] for item in self.items) * 60
        data = {"verified": True} if name == "clear_cart" else {
            "items": [{**item, "itemName": "Eggs" if item["skuId"] in {"eggs", "eggs-6"} else "Milk",
                       "itemVariant": "500 ml" if item["skuId"] == "milk-500" else "1 L"} for item in self.items],
            "selectedAddressDetails": {"id": "home-id", "category": "Home"},
            "cartTotalAmount": str(amount),
            "billBreakdown": {
                "lineItems": [{"label": "Items", "value": str(amount)}, {"label": "Handling", "value": "5"}],
                "toPay": {"label": "To pay", "value": str(amount + 5)},
            },
        }
        if not self.items and name == "get_cart":
            data = {"items": [], "cartAbsent": True}
        return httpx.Response(200, json={
            "jsonrpc": "2.0", "id": 1, "result": {"structuredContent": data},
        })


class InterruptedWrite(BaseException):
    """Interrupt the worker after the provider commits but before it replies."""


PROVIDER = CartProvider()
UNCERTAIN_PROVIDER = CartProvider()
READ_ONLY_PROVIDER = AddressPreview()
DENIED_PROVIDER = CartProvider()
READ_FAILED_PROVIDER = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PROVIDER)], indirect=True)
async def test_outside_edit_and_interrupted_write_are_never_replayed(local_app):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(body: str, event: str, button=None) -> str:
        assert (await deliver(client, PHONE, body, event=event, button=button)).status_code == 200
        await process(client)
        return PROVIDER.texts[-1]

    cipher = Fernet(TOKEN_KEY.encode())
    stored = json.loads(cipher.decrypt(await pool.fetchval("SELECT encrypted_tokens FROM swiggy_connections")))
    del stored["cart_generation"]
    await pool.execute("UPDATE swiggy_connections SET encrypted_tokens = $1", cipher.encrypt(json.dumps(stored).encode()))

    bill = await chat("cart", "wamid.cart-read")
    assert "1. Milk" in bill and "Full total: ₹65" in bill
    assert "To edit this cart" not in bill
    PROVIDER.items[0]["quantity"] = 2
    latest = await chat("make milk three", "wamid.cart-stale")
    assert "repeat" in latest
    assert "To edit this cart" not in latest
    assert PROVIDER.cart_calls == ["get_cart", "get_cart"]

    PROVIDER.interrupt_write = True
    with pytest.raises(InterruptedWrite):
        await chat("make milk three", "wamid.cart-interrupted")
    PROVIDER.interrupt_write = False
    await pool.execute("UPDATE swiggy_connections SET access_expires_at = now() - interval '1 second'")
    assert "× 3" in await chat("cart", "wamid.cart-reconcile")
    assert PROVIDER.cart_calls.count("update_cart") == 1
    assert PROVIDER.items[0]["quantity"] == 3

    assert "Which delivery address" in await chat("find milk 500 ml", "wamid.cart-search-address")
    search = await chat("1", "wamid.cart-search")
    assert "500 ml" in search
    assert "add 1" not in search
    assert "500 ml" in await chat("Add two of that one", "wamid.cart-offer")
    accepted = PROVIDER.button
    added = await chat("", "wamid.cart-add", accepted)
    assert "Cart updated" in added
    assert [(item["skuId"], item["quantity"]) for item in PROVIDER.items] == [
        ("milk-1", 3), ("milk-500", 2),
    ]
    await chat("", "wamid.cart-add", accepted)
    assert PROVIDER.cart_calls.count("update_cart") == 2
    assert "To edit this cart" not in added
    await deliver(client, PHONE, "remove Milk (1 L)", event="wamid.cart-remove")
    await deliver(client, PHONE, "make milk two", event="wamid.cart-stale-queued")
    await process(client)
    assert "repeat" in PROVIDER.texts[-1]
    assert [item["skuId"] for item in PROVIDER.items] == ["milk-500"]

    assert "To edit this cart" not in PROVIDER.texts[-1]
    await chat("Empty my cart", "wamid.clear-offer")
    PROVIDER.interrupt_clear = True
    assert "Cart updated" in await chat("", "wamid.cart-clear", PROVIDER.button)
    assert "empty" in PROVIDER.texts[-1]
    assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
    assert PROVIDER.cart_calls.count("clear_cart") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNCERTAIN_PROVIDER)], indirect=True)
async def test_unconfirmed_result_blocks_later_writes(local_app):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(UNCERTAIN_PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    await deliver(client, PHONE, "address", event="wamid.pick-address")
    await process(client)
    await deliver(client, PHONE, "1 as default", event="wamid.save-address")
    await process(client)
    assert "default is Home" in UNCERTAIN_PROVIDER.texts[-1]
    default_before = await pool.fetchval("SELECT encrypted_default_address FROM shopping_state")

    await deliver(client, PHONE, "cart", event="wamid.first-read")
    await process(client)
    assert "To edit this cart" not in UNCERTAIN_PROVIDER.texts[-1]
    UNCERTAIN_PROVIDER.ignore_write = True
    await deliver(client, PHONE, "make milk four", event="wamid.timeout")
    await process(client)
    assert "paused cart edits" in UNCERTAIN_PROVIDER.texts[-1]

    assert await pool.fetchval("SELECT octet_length(target_digest) FROM shopping_cart_claim") == 32
    outgoing = await start(client)
    await deliver(client, PHONE, outgoing, event="wamid.reconnect")
    await process(client)
    [state] = parse_qs(urlsplit(UNCERTAIN_PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)
    assert await pool.fetchval("SELECT octet_length(target_digest) FROM shopping_cart_claim") == 32
    assert await pool.fetchval("SELECT encrypted_default_address FROM shopping_state") is not None

    await pool.execute(
        """
        UPDATE shopping_state SET session_saved_at = now() - interval '2 hours',
            session_expires_at = now() - interval '1 hour'
        """
    )
    UNCERTAIN_PROVIDER.items[0]["quantity"] = 4
    await deliver(client, PHONE, "remove milk", event="wamid.new-edit")
    await process(client)
    assert "paused cart edits" in UNCERTAIN_PROVIDER.texts[-1]
    await pool.execute("UPDATE shopping_cart_claim SET target_expires_at = clock_timestamp() - interval '1 second'")
    UNCERTAIN_PROVIDER.items[0]["quantity"] = 4
    await deliver(client, PHONE, "remove milk", event="wamid.after-expiry")
    await process(client)
    assert "earlier cart change anymore" in UNCERTAIN_PROVIDER.texts[-1]
    assert "To edit this cart" not in UNCERTAIN_PROVIDER.texts[-1]
    expired = await pool.fetchrow("SELECT target_digest, target_expires_at FROM shopping_cart_claim")
    assert expired is not None and tuple(expired) == (None, None)
    UNCERTAIN_PROVIDER.calls.clear()
    await deliver(client, PHONE, "address", event="wamid.check-default")
    await process(client)
    assert "Using Home" in UNCERTAIN_PROVIDER.texts[-1]
    assert default_before is not None
    assert UNCERTAIN_PROVIDER.cart_calls == [
        "get_cart", "get_cart", "update_cart", "get_cart", "get_cart", "get_cart",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, READ_ONLY_PROVIDER)], indirect=True)
async def test_worker_expires_cart_digest_with_cart_writes_disabled(local_app):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(READ_ONLY_PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    await pool.execute(Path("db/local-cart-claims.sql").read_text(encoding="utf-8"))
    await pool.execute(
        """
        INSERT INTO shopping_cart_claim (sender_hash, target_digest, target_expires_at)
        SELECT sender_hash, $1, clock_timestamp() - interval '1 second' FROM swiggy_connections
        """, bytes(32),
    )
    await process(client)
    expired = await pool.fetchrow("SELECT target_digest, target_expires_at FROM shopping_cart_claim")
    assert expired is not None and tuple(expired) == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("local_app", "provider", "denied"),
    [
        ((exchange, DENIED_PROVIDER), DENIED_PROVIDER, True),
        ((exchange, READ_FAILED_PROVIDER), READ_FAILED_PROVIDER, False),
    ],
    indirect=["local_app"],
)
async def test_write_denial_differs_from_readback_auth_failure(local_app, provider, denied):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(provider.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    await deliver(client, PHONE, "cart", event="wamid.denial-baseline")
    await process(client)
    assert "To edit this cart" not in provider.texts[-1]
    provider.deny_write = denied
    provider.refuse_readback = True
    await deliver(client, PHONE, "make milk two", event="wamid.denial-try")
    await process(client)
    assert ("declined" if denied else "paused cart edits") in provider.texts[-1]
    claim = await pool.fetchrow("SELECT target_digest, write_denied FROM shopping_cart_claim")
    assert claim["write_denied"] is denied
    if denied:
        assert claim["target_digest"] is None
        reconnect = await start(client)
        await deliver(client, PHONE, reconnect, event="wamid.denial-reconnect")
        await process(client)
        [state] = parse_qs(urlsplit(provider.texts[-1].split()[-1]).query)["state"]
        assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
        await process(client)
        assert await pool.fetchval("SELECT write_denied FROM shopping_cart_claim") is True

    # The next read sees the original state in either scenario. On success the
    # provider had acknowledged a different cart, so the mismatch stays blocked.
    provider.items[0]["quantity"] = 1
    await deliver(client, PHONE, "cart", event="wamid.denial-read")
    await process(client)
    assert "× 1" in provider.texts[-1]
    if denied:
        assert "declined" in provider.texts[-1]
        assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 0
    else:
        assert "paused cart edits" in provider.texts[-1]
        assert await pool.fetchval("SELECT count(*) FROM shopping_cart_claim") == 1
    assert provider.cart_calls.count("update_cart") == 1
