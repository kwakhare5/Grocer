"""Catalog and bill regressions through the signed WhatsApp journey."""

import json

import httpx
import pytest
import test_connect_handoff
from test_connect_handoff import exchange
from test_prose import connect
from test_shared_shopping import DefaultShopper

local_app = test_connect_handoff.local_app
pytestmark = pytest.mark.asyncio


class CompactReader(DefaultShopper):
    def __init__(self):
        super().__init__()
        self.reads = []

    def classify(self, request):
        response = super().classify(request)
        payload = response.json()
        payload["choices"][0]["message"]["content"] = json.dumps({"reads": self.reads})
        return httpx.Response(200, json=payload)


class CatalogFailure(CompactReader):
    def search_products(self, args):
        if args["query"] == "eggs":
            self.search_calls.append((args["addressId"], args["query"]))
            return httpx.Response(503, json={"message": "private stock system failure"})
        return super().search_products(args)


BROWSE = CompactReader()
FAILED_SEARCH = CatalogFailure()
PRIVATE = CompactReader()
RESUME = CompactReader()
MOVED = CompactReader()


@pytest.mark.parametrize("local_app", [(exchange, BROWSE)], indirect=True)
async def test_mixed_search_and_bill_can_browse_same_search_through_typed_path(local_app):
    chat = await connect(local_app[0], BROWSE)
    await chat("Use my home today")
    request = "Look up milk and tell me what I owe"
    BROWSE.reads = [{"kind": "search", "item": "milk"}, {"kind": "cart_read"}]
    reply = await chat(request)
    assert "Best match:" in reply and "Milk" in reply and "Full total: ₹65" in reply

    for browse in ("Could I see the alternatives?", "show me more"):
        BROWSE.reads = [{"kind": "more_options"}]
        options = await chat(browse)
        assert "500 ml" in options and "Available matches" in options, options

    assert [turn["message"] for turn in BROWSE.inputs] == [
        request, "Could I see the alternatives?", "show me more",
    ]
    assert BROWSE.search_calls == [("home-id", "milk")]
    assert BROWSE.cart_calls == ["get_cart"]
    assert not BROWSE.cart_check_inputs and not BROWSE.writes and not BROWSE.button


@pytest.mark.parametrize("local_app", [(exchange, FAILED_SEARCH)], indirect=True)
async def test_failed_search_keeps_independent_bill_without_reusing_an_old_catalog(local_app):
    chat = await connect(local_app[0], FAILED_SEARCH)
    await chat("Use my home today")
    FAILED_SEARCH.reads = [{"kind": "search", "item": "milk"}]
    assert "Best match:" in await chat("Look up milk")

    request = "Look up eggs and tell me what I owe"
    FAILED_SEARCH.reads = [{"kind": "search", "item": "eggs"}, {"kind": "cart_read"}]
    reply = await chat(request)
    assert "Full total: ₹65" in reply and "couldn’t check stock or prices" in reply
    assert "private stock system failure" not in reply
    browse = "show me more"
    FAILED_SEARCH.reads = [{"kind": "more_options"}]
    assert "Available matches" not in await chat(browse)
    assert FAILED_SEARCH.search_calls == [("home-id", "milk"), ("home-id", "eggs")]
    assert FAILED_SEARCH.cart_calls == ["get_cart"]
    assert not FAILED_SEARCH.cart_check_inputs and not FAILED_SEARCH.writes


@pytest.mark.parametrize("local_app", [(exchange, PRIVATE)], indirect=True)
async def test_mixed_private_request_does_not_leak_or_guess_a_search(local_app):
    chat = await connect(local_app[0], PRIVATE)
    await chat("Use my home today")
    public = "Look up milk"
    private_detail = "g2-fixture@example.invalid"
    PRIVATE.reads = [{"kind": "search", "item": "milk"}]
    reply = await chat(f"{public}. Email the result to {private_detail}.")

    assert private_detail not in reply and not PRIVATE.writes
    if PRIVATE.inputs:
        assert [turn["message"].rstrip(".") for turn in PRIVATE.inputs] == [public]
        assert PRIVATE.search_calls == [("home-id", "milk")]
    else:
        assert "personal details" in reply and not PRIVATE.search_calls


@pytest.mark.parametrize("local_app", [(exchange, RESUME)], indirect=True)
async def test_two_catalog_reads_resume_after_one_address_choice(local_app):
    chat = await connect(local_app[0], RESUME)
    RESUME.reads = [{"kind": "search", "item": "milk"}, {"kind": "search", "item": "eggs"}]
    request = "Look up milk and eggs"
    prompt = await chat(request)
    assert "delivery address" in prompt and "Home" in prompt and "Work" in prompt
    assert not RESUME.search_calls

    reply = await chat("Use my home today")
    assert "Milk" in reply and "Eggs" in reply
    assert [turn["message"] for turn in RESUME.inputs] == [request]
    assert RESUME.search_calls == [("home-id", "milk"), ("home-id", "eggs")]
    assert not RESUME.cart_check_inputs and not RESUME.cart_calls and not RESUME.writes


@pytest.mark.parametrize("local_app", [(exchange, MOVED)], indirect=True)
async def test_browsing_cannot_reuse_a_search_for_a_removed_address(local_app):
    chat = await connect(local_app[0], MOVED)
    await chat("Use my home today")
    MOVED.reads = [{"kind": "search", "item": "milk"}]
    assert "Best match:" in await chat("Look up milk")

    MOVED.saved = [("work-id", "Work")]
    MOVED.reads = [{"kind": "more_options"}]
    reply = await chat("Could I see the alternatives?")
    assert "delivery address is no longer current" in reply and "Available matches" not in reply
    assert MOVED.search_calls == [("home-id", "milk")]
    assert not MOVED.cart_check_inputs and not MOVED.cart_calls and not MOVED.writes
