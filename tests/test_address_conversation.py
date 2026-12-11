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


def confirmation(reply: str) -> str:
    match = re.search(r"confirm address [a-f0-9]{12}", reply)
    assert match is not None, reply
    return match[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PROVIDER)], indirect=True)
async def test_address_writes_require_confirmation_and_never_replay_lost_reply(local_app):
    client, _ = local_app
    command = await start(client)
    await deliver(client, PHONE, command)
    await process(client)
    [state] = parse_qs(urlsplit(PROVIDER.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(body: str, event: str) -> str:
        assert (await deliver(client, PHONE, body, event=event)).status_code == 200
        await process(client)
        return PROVIDER.texts[-1]

    await chat("addresses", "wamid.address-list-start")
    await chat("add address", "wamid.address-add-start")
    assert "Start your reply" in await chat("Test Shopper at 1 Sample Road", "wamid.address-unstructured")
    details = "address details 1 Sample Road, Test City 560001 | Test Shopper | 9000000000 | HOME"
    to_save = confirmation(await chat(details, "wamid.address-details"))
    assert "Please confirm" in await chat("Actually this is 2 Sample Road", "wamid.address-unstructured-after")
    assert not PROVIDER.intent_calls
    assert not PROVIDER.writes
    assert "9000000000" not in PROVIDER.texts[-1]
    assert "saved your address" in await chat(to_save, "wamid.address-save")
    assert "isn’t current" in await chat(to_save, "wamid.address-repeat-save")
    assert PROVIDER.writes[0]["arguments"]["postalCode"] == "560001"

    choices = await chat("delete address", "wamid.address-list-delete")
    assert "3. New Home" in choices
    to_delete = confirmation(await chat("delete address 3", "wamid.address-choose-delete"))
    PROVIDER.changed = True
    assert "changed in Swiggy" in await chat(to_delete, "wamid.address-changed")
    assert len(PROVIDER.writes) == 1
    await chat("delete address", "wamid.address-list-current")
    current_prompt = await chat("delete address 3", "wamid.address-choose-current")
    assert "Edited test street" in current_prompt
    to_delete = confirmation(current_prompt)
    assert "Check your saved addresses" in await chat(to_delete, "wamid.address-delete")
    assert "isn’t current" in await chat(to_delete, "wamid.address-repeat-delete")
    assert [operation["name"] for operation in PROVIDER.writes] == ["create_address", "delete_address"]
    assert PROVIDER.writes[-1]["arguments"] == {"addressId": "new-address"}
    assert "New Home" not in await chat("addresses", "wamid.address-list-after")
