"""Exercise address confirmations through the signed WhatsApp webhook."""

import json
import re
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import test_connect_handoff
from test_connect_handoff import (
    PHONE,
    AddressPreview,
    deliver,
    exchange,
    process,
    start,
)

local_app = test_connect_handoff.local_app


class AddressMutations(AddressPreview):
    address_writes_enabled = True

    def __init__(self):
        super().__init__()
        self.address_transport = httpx.MockTransport(self.handle)
        self.writes = []
        self.intent_calls = []
        self.intent_transport = httpx.MockTransport(self.classify)
        self.changed = False

    def classify(self, request: httpx.Request) -> httpx.Response:
        self.intent_calls.append(request)
        return httpx.Response(503)

    def handle(self, request: httpx.Request) -> httpx.Response:
        params = json.loads(request.content).get("params")
        if params is None or params["name"] not in {"create_address", "delete_address"}:
            response = self.get_addresses(request)
            if self.changed and params and params["name"] == "get_addresses" and response.is_success:
                payload = response.json()
                for item in payload["result"]["structuredContent"]["data"]["addresses"]:
                    if item["id"] == "new-address":
                        item["addressLine"] = "Edited test street"
                return httpx.Response(200, json=payload)
            return response
        self.writes.append(params)
        if params["name"] == "delete_address":
            self.saved = [(i, label) for i, label in self.saved if i != params["arguments"]["addressId"]]
            raise httpx.ReadTimeout("reply lost after the provider applies deletion")
        self.saved.append(("new-address", "New Home"))
        return httpx.Response(200, json={
            "jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"addressId": "new-address"}},
        })


PROVIDER = AddressMutations()


def confirmation(provider, reply: str) -> str:
    assert re.fullmatch("address:[a-f0-9]{32}", provider.button)
    assert "confirm address " not in reply and provider.button[8:] not in reply
    return provider.button


async def enter_address(provider, chat, event):
    for i, value in enumerate(("1 Sample Road", "Test City", "560001", "Test Shopper", "9000000000", "home")):
        reply = await chat(value, f"{event}-{i}")
    assert "Sample Road" in reply
    return confirmation(provider, reply)


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PROVIDER)], indirect=True)
async def test_address_writes_require_confirmation_and_never_replay_lost_reply(local_app):
    client, pool = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(body: str, event: str) -> str:
        assert (await deliver(client, PHONE, "", event=event, button=body) if body.startswith("address:") else await deliver(client, PHONE, body, event=event)).status_code == 200
        await process(client)
        return PROVIDER.texts[-1]

    await chat("addresses", "wamid.address-list-start")
    await chat("add address", "wamid.address-add-start")
    assert "street" in await chat("Test Shopper at 1 Sample Road", "wamid.address-unstructured")
    to_save = await enter_address(PROVIDER, chat, "wamid.address-details")
    assert "Please confirm" in await chat("Actually this is 2 Sample Road", "wamid.address-unstructured-after")
    assert not PROVIDER.intent_calls
    assert not PROVIDER.writes
    assert "9000000000" not in PROVIDER.texts[-1]
    assert "saved your address" in await chat(to_save, "wamid.address-save")
    assert "isn’t current" in await chat(to_save, "wamid.address-repeat-save")
    assert PROVIDER.writes[0]["arguments"]["postalCode"] == "560001"

    choices = await chat("delete address", "wamid.address-list-delete")
    assert "3. New Home" in choices
    to_delete = confirmation(PROVIDER, await chat("delete address 3", "wamid.address-choose-delete"))
    PROVIDER.changed = True
    assert "changed in Swiggy" in await chat(to_delete, "wamid.address-changed")
    assert len(PROVIDER.writes) == 1
    await chat("delete address", "wamid.address-list-current")
    current_prompt = await chat("delete address 3", "wamid.address-choose-current")
    assert "Edited test street" in current_prompt
    to_delete = confirmation(PROVIDER, current_prompt)
    assert "Check your saved addresses" in await chat(to_delete, "wamid.address-delete")
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 1
    assert "confirmed the address was deleted" in await chat("check address change", "wamid.address-check-delete")
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 0
    assert "isn’t current" in await chat(to_delete, "wamid.address-repeat-delete")
    assert [operation["name"] for operation in PROVIDER.writes] == ["create_address", "delete_address"]
    assert PROVIDER.writes[-1]["arguments"] == {"addressId": "new-address"}
    assert "New Home" not in await chat("addresses", "wamid.address-list-after")


class InterruptedCreate(AddressPreview):
    address_writes_enabled = True

    def __init__(self, denial=None):
        super().__init__()
        self.address_transport = httpx.MockTransport(self.handle)
        self.denial = denial
        self.read_status = 200
        self.mislabel_page = False
        self.saved_rows = [self.address_row("same-address-before", "1 Sample Road, Test City 560001")]
        self.pool = None
        self.pages = []
        self.writes = 0

    @staticmethod
    def address_row(address_id, line):
        return {
            "id": address_id, "addressLine": line, "phoneNumber": "9000000000", "addressCategory": "HOME",
        }

    async def handle(self, request):
        params = json.loads(request.content)["params"]
        if params["name"] == "get_addresses":
            if self.read_status != 200:
                return httpx.Response(self.read_status)
            page = params["arguments"]["page"]
            self.pages.append(page)
            return httpx.Response(200, json={
                "jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {
                    "addresses": self.saved_rows[page - 1:page],
                    "pagination": {
                        "page": page + int(self.mislabel_page), "totalPages": len(self.saved_rows),
                        "total": len(self.saved_rows), "hasMore": page < len(self.saved_rows),
                    },
                }},
            })
        assert params["name"] == "create_address"
        assert self.pool is not None
        record = await self.pool.fetchrow(
            "SELECT operation, octet_length(target_digest) AS target_size FROM shopping_address_claim",
        )
        assert record and dict(record) == {"operation": "create", "target_size": 32}
        assert await self.pool.fetchval(
            "SELECT processed_at IS NOT NULL FROM shopping_inbox WHERE event_id = 'wamid.address-save-crash'",
        )
        self.writes += 1
        if self.denial is not None:
            return httpx.Response(self.denial)
        self.saved_rows.append(self.address_row("created-address", params["arguments"]["fullAddress"]))
        raise RuntimeError("synthetic crash after provider mutation")


CRASH_PROVIDER = InterruptedCreate()
RECONNECT_PROVIDER = InterruptedCreate()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app,provider,reconnect", [
    ((exchange, CRASH_PROVIDER), CRASH_PROVIDER, False),
    ((exchange, RECONNECT_PROVIDER), RECONNECT_PROVIDER, True),
], indirect=["local_app"])
async def test_committed_address_create_claim_recovers_only_a_proven_change(local_app, provider, reconnect):
    client, pool = local_app
    provider.pool = pool

    async def authorize(event):
        command = await start(client)
        await deliver(client, PHONE, command, event=event)
        await process(client)
        [state] = parse_qs(urlsplit(provider.texts[-1].split()[-1]).query)["state"]
        assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
        await process(client)

    async def chat(body, event):
        assert (await deliver(client, PHONE, "", event=event, button=body) if body.startswith("address:") else await deliver(client, PHONE, body, event=event)).status_code == 200
        await process(client)
        return provider.texts[-1]

    await authorize("wamid.address-connect")
    await chat("add address", "wamid.address-add")
    to_save = await enter_address(provider, chat, "wamid.address-enter")
    assert (await deliver(client, PHONE, "", button=to_save, event="wamid.address-save-crash")).status_code == 200
    with pytest.raises(RuntimeError, match="synthetic crash"):
        await process(client)

    assert "edits here are paused" in await chat("add address", "wamid.address-no-retry")
    if reconnect:
        await authorize("wamid.address-reconnect")
        pages_before = len(provider.pages)
        assert "edits here are paused" in await chat("check address change", "wamid.address-check-new-session")
        assert len(provider.pages) == pages_before

        await pool.execute("UPDATE shopping_address_claim SET expires_at = now() - interval '1 minute'")
        assert "can’t verify the earlier change" in await chat("check address change", "wamid.address-expired")
        claim = await pool.fetchrow("SELECT * FROM shopping_address_claim")
        assert claim is not None and claim["write_denied"] is False
        assert all(value is None for key, value in claim.items() if key not in {"sender_hash", "write_denied"})
        await pool.execute("DELETE FROM swiggy_connections")
    else:
        actual = provider.saved_rows.pop()
        assert "edits here are paused" in await chat("check address change", "wamid.address-old-only")
        provider.saved_rows.append({**actual, "addressLine": actual["addressLine"].upper()})
        assert "edits here are paused" in await chat("check address change", "wamid.address-normalized")
        provider.saved_rows[-1] = actual
        provider.saved_rows.append({**actual, "id": "another-matching-address"})
        assert "edits here are paused" in await chat("check address change", "wamid.address-duplicates")
        provider.saved_rows.pop()
        provider.mislabel_page = True
        await chat("check address change", "wamid.address-mislabeled-page")
        assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 1
        provider.mislabel_page = False
        assert "confirmed a new matching address" in await chat("check address change", "wamid.address-recovered")
        assert provider.pages[-2:] == [1, 2]

    assert provider.writes == 1
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 0


DENIED_401 = InterruptedCreate(denial=401)
DENIED_403 = InterruptedCreate(denial=403)


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app,provider", [
    ((exchange, DENIED_401), DENIED_401),
    ((exchange, DENIED_403), DENIED_403),
], indirect=["local_app"])
async def test_address_create_requires_provable_baseline_and_recovers_authoritative_denial(local_app, provider):
    client, pool = local_app
    provider.pool = pool
    connect_command = await start(client)
    await deliver(client, PHONE, connect_command, event="wamid.address-connect")
    await process(client)
    [state] = parse_qs(urlsplit(provider.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(body, event):
        assert (await deliver(client, PHONE, "", event=event, button=body) if body.startswith("address:") else await deliver(client, PHONE, body, event=event)).status_code == 200
        await process(client)
        return provider.texts[-1]

    complete = provider.saved_rows[0]
    provider.saved_rows[0] = {k: v for k, v in complete.items() if k != "phoneNumber"}
    await chat("add address", "wamid.address-add")
    to_save = await enter_address(provider, chat, "wamid.address-enter")
    assert "didn’t provide enough saved address details" in await chat(to_save, "wamid.address-incomplete")
    assert provider.writes == 0
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 0

    provider.saved_rows[0] = complete
    await chat("add address", "wamid.address-add-confirm")
    to_save = await enter_address(provider, chat, "wamid.address-enter-complete")
    assert "Swiggy declined" in await chat(to_save, "wamid.address-save-crash")
    claim = await pool.fetchrow("SELECT * FROM shopping_address_claim")
    assert claim is not None and claim["write_denied"] is True and claim["target_digest"] is None
    assert provider.writes == 1

    provider.read_status = 503
    await chat("check address change", "wamid.address-check-unavailable")
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 1
    provider.read_status = 200
    assert "didn’t apply" in await chat("check address change", "wamid.address-check-denied")
    assert await pool.fetchval("SELECT count(*) FROM shopping_address_claim") == 0
    assert provider.writes == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PROVIDER)], indirect=True)
async def test_private_phone_reply_is_processed_locally_after_address_prompt(local_app):
    client, _ = local_app
    command = await start(client)
    await deliver(client, PHONE, command, event="wamid.private-start")
    await process(client)
    [state] = parse_qs(urlsplit(PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)
    await deliver(client, PHONE, "add address", event="wamid.private-add")
    await process(client)
    before_replies = len(PROVIDER.texts)
    before_model = len(PROVIDER.intent_calls)
    before_writes = len(PROVIDER.writes)
    await deliver(client, PHONE, "9000000000", event="wamid.private-phone")
    await process(client)
    assert len(PROVIDER.texts) == before_replies + 1
    assert len(PROVIDER.intent_calls) == before_model
    assert len(PROVIDER.writes) == before_writes
    assert "9000000000" not in PROVIDER.texts[-1]
