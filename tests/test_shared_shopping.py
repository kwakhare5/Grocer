"""Signed shopping journeys using scripted Groq, Instamart and Meta HTTP."""
import json

import httpx
import pytest
import test_connect_handoff
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import CartButtons, connect

local_app = test_connect_handoff.local_app


class SharedShopper(CartButtons):
    shared_shopping_enabled = True

    def __init__(self):
        super().__init__()
        self.intent_transport = httpx.MockTransport(self.classify)
        self.inputs = []
        self.groups = []
        self.cart_check = None
        self.cart_check_inputs = []
        self.needs_clarification = False
        self.fee = 5
        self.writes = []
        self.reject_next_reply = False

    def get_cart(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "update_cart":
            self.writes.append(params["arguments"])
        response = super().get_cart(request)
        if params.get("name") == "get_cart" and response.is_success:
            envelope = response.json()
            data = envelope["result"]["structuredContent"]
            if "billBreakdown" in data:
                data["billBreakdown"]["lineItems"][1]["value"] = str(self.fee)
                data["billBreakdown"]["toPay"]["value"] = str(int(data["cartTotalAmount"]) + self.fee)
            return httpx.Response(200, json=envelope)
        return response

    async def handle_async_request(self, request):
        if self.reject_next_reply:
            self.reject_next_reply = False
            return httpx.Response(403)
        return await super().handle_async_request(request)

    def classify(self, request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][-1]["content"])
        schema = payload["response_format"]["json_schema"]["name"]
        if schema == "cart_request_check":
            assert "question about the current quantity" in payload["messages"][0]["content"]
            self.cart_check_inputs.append(context)
            groups = self.cart_check
        else:
            assert schema == "shopping_plan"
            self.inputs.append(context)
            groups = self.groups
        if groups is None:
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"groups": groups, "needs_clarification": self.needs_clarification}),
        }}]})


def group(
    kind, source, *, query=None, target=None, target_source=None, quantity=None, unit=None,
    quantity_source=None, polarity="affirmative",
):
    return {"actions": [{
        "kind": kind, "source": source, "query": query, "target": target, "target_source": target_source,
        "quantity": quantity, "unit": unit, "quantity_source": quantity_source,
        "unit_source": "packs" if quantity_source is not None and unit == "packs" else None,
        "polarity": polarity,
    }], "conditions": [], "dependent": False}


READS = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, READS)], indirect=True)
async def test_unseen_search_and_bill_share_the_typed_webhook_path(local_app):
    chat = await connect(local_app[0], READS)
    await chat("Use my home today")
    READS.groups = [
        group("search", "Look up milk", query="milk"),
        group("cart_read", "and tell me what I owe"),
    ]
    request = "Look up milk and tell me what I owe"
    reply = await chat(request)
    assert READS.inputs == [{"message": request, "cart_item": None}]
    assert "Milk" in reply and "Full total: ₹65" in reply
    assert READS.search_calls == [("home-id", "milk")]
    assert READS.cart_calls == ["get_cart"]


FOLLOW_UP = SharedShopper()


BATCH = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, BATCH)], indirect=True)
async def test_one_approved_cart_list_replaces_two_exact_packs_and_returns_one_bill(local_app):
    chat = await connect(local_app[0], BATCH)
    await chat("Use my home today")
    BATCH.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    add = "Add two more packs of milk"
    replace = "and make eggs three packs."
    BATCH.groups = [
        group("cart_add", add, target_source="milk", quantity=2, unit="packs", quantity_source="two"),
        group("cart_set", replace, target_source="eggs", quantity=3, unit="packs", quantity_source="three"),
    ]
    BATCH.cart_check = BATCH.groups
    offer = await chat(f"{add} {replace}")
    assert "Milk (1 L)" in offer and "Eggs (1 L)" in offer, offer
    assert BATCH.button and not BATCH.writes
    bill = await chat("", BATCH.button)
    assert bill.count("Full total:") == 1 and "Full total: ₹365" in bill
    assert BATCH.writes == [{"selectedAddressId": "home-id", "items": [
        {"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 3},
        {"spinId": "spin-eggs", "skuId": "eggs", "quantity": 3},
    ]}]


QUANTITY_QUESTION = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, QUANTITY_QUESTION)], indirect=True)
async def test_cart_quantity_question_cannot_become_a_change_offer(local_app):
    shopper = QUANTITY_QUESTION
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.groups = [group("cart_read", "Show my cart")]
    assert "Full total: ₹65" in await chat("Show my cart")

    shopper.items[0]["quantity"] = 2
    question = "Is it three packs?"
    shopper.groups = [group(
        "cart_set", question, target="cart_item", target_source="it", quantity=3, unit="packs", quantity_source="three",
    )]
    shopper.cart_check = [group("cart_read", question)]
    reply = await chat(question)
    assert shopper.inputs[-1] == {"message": question, "cart_item": "cart_item"}
    assert "Milk (1 L) × 2" in reply and "Full total: ₹125" in reply, reply
    assert shopper.cart_check_inputs == [shopper.inputs[-1]]
    assert shopper.cart_calls == ["get_cart", "get_cart"]
    assert not shopper.button and not shopper.writes
    shopper.groups = [group("cart_read", "Show my cart")]
    assert reply == await chat("Show my cart")


UNCERTAIN_CHANGE = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNCERTAIN_CHANGE)], indirect=True)
async def test_quantity_change_requires_matching_independent_interpretation(local_app):
    shopper = UNCERTAIN_CHANGE
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    request = "Could you make it three packs?"
    change = group(
        "cart_set", request, target="cart_item", target_source="it", quantity=3, unit="packs", quantity_source="three",
    )
    different_quantity = group(
        "cart_set", request, target="cart_item", target_source="it", quantity=4, unit="packs",
        quantity_source="three",
    )
    for checked_groups in (None, [group("unresolved", request)], [different_quantity]):
        shopper.groups = [group("cart_read", "Show my cart")]
        await chat("Show my cart")
        shopper.groups = [change]
        shopper.cart_check = checked_groups
        assert "No cart changes were made." in await chat(request)
        assert not shopper.button and not shopper.writes
    assert shopper.cart_calls == ["get_cart"] * 3


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, FOLLOW_UP)], indirect=True)
async def test_accepted_cart_context_yields_exact_approved_replacement_and_complete_bill(local_app):
    client, _ = local_app
    chat = await connect(client, FOLLOW_UP)
    await chat("Use my home today")
    FOLLOW_UP.groups = [group("cart_read", "What do I owe")]
    assert "Full total: ₹65" in await chat("What do I owe")
    text = "Could you make this pack three packs?"
    FOLLOW_UP.groups = [
        group("cart_set", text, target="cart_item", target_source="this", quantity=3, unit="packs",
              quantity_source="three"),
    ]
    FOLLOW_UP.cart_check = [
        group("cart_set", text, target="cart_item", target_source="this pack", quantity=3, unit="packs",
              quantity_source="three"),
    ]
    prompt = await chat(text)
    assert FOLLOW_UP.inputs[-1] == {"message": text, "cart_item": "cart_item"}
    assert "Milk (1 L)" in prompt and "3 packs" in prompt
    assert "update_cart" not in FOLLOW_UP.cart_calls
    assert FOLLOW_UP.button
    bill = await chat("", FOLLOW_UP.button)
    assert "Cart updated." in bill
    assert "Items: ₹180" in bill and "Handling: ₹5" in bill and "Full total: ₹185" in bill
    assert FOLLOW_UP.writes == [{
        "selectedAddressId": "home-id", "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 3}],
    }]
    repeat_event = f"wamid.prose{len(FOLLOW_UP.texts) - 1}"
    await deliver(client, PHONE, "", event=repeat_event, button=FOLLOW_UP.button)
    await process(client)
    assert FOLLOW_UP.cart_calls.count("update_cart") == 1


UNSAFE = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNSAFE)], indirect=True)
async def test_private_omitted_and_linked_requests_make_no_cart_change(local_app):
    chat = await connect(local_app[0], UNSAFE)
    await chat("Use my home today")
    private = ("My name is Sample Shopper", "Flat 2B, Sample Street", "My card number is 12345678",
               "My order number is 12")
    for text in private:
        await chat(text)
    assert not UNSAFE.inputs and not UNSAFE.cart_calls

    conditional_read = "Only search for milk if eggs are available"
    checked_read = group("search", conditional_read, query="milk")
    checked_read["conditions"] = ["if eggs are available"]
    checked_read["dependent"] = True
    UNSAFE.cart_check = [checked_read]
    for source in ("search for milk", conditional_read):
        UNSAFE.groups = [group("search", source, query="milk")]
        assert "No cart changes" in await chat(conditional_read)
    assert not UNSAFE.search_calls

    UNSAFE.groups = [group("cart_read", "Show my cart")]
    await chat("Show my cart")
    request = "Make it three packs only if eggs are available"
    UNSAFE.groups = [group(
        "cart_set", "Make it three packs", target="cart_item", target_source="it", quantity=3, unit="packs",
        quantity_source="three",
    )]
    assert "No cart changes" in await chat(request)
    assert UNSAFE.inputs[-1]["cart_item"] == "cart_item" and not UNSAFE.button
    UNSAFE.groups = [group("cart_read", "Show my cart")]
    await chat("Show my cart")
    conditional = group(
        "cart_set", request, target="cart_item", target_source="it", quantity=3, unit="packs",
        quantity_source="three",
    )
    conditional["conditions"] = ["only if eggs are available"]
    conditional["dependent"] = True
    UNSAFE.groups = [conditional]
    assert "No cart changes" in await chat(request)
    assert not UNSAFE.button and not UNSAFE.writes

    UNSAFE.items[0]["quantity"] = 2
    for text, target_source, checked_kind, checked_target in (
        ("I wouldn’t make it three packs", "it", "unresolved", None),
        ("Could you add three more packs to it", "it", "cart_add", "it"),
        ("Put three packs of bread in my cart", "bread", "cart_add", "bread"),
        ("Make it three packs of bread", "it", "cart_set", "bread"),
    ):
        UNSAFE.groups = [group("cart_read", "Show my cart")]
        await chat("Show my cart")
        UNSAFE.groups = [
            group("cart_set", text, target="cart_item", target_source=target_source, quantity=3, unit="packs",
                  quantity_source="three"),
        ]
        UNSAFE.cart_check = [group("unresolved", text, polarity="negative")] if checked_target is None else [
            group(checked_kind, text, target="cart_item" if checked_target == "it" else None,
                  target_source=checked_target, quantity=3, unit="packs", quantity_source="three"),
        ]
        assert "No cart changes" in await chat(text)
        assert not UNSAFE.button and not UNSAFE.writes


PARTIAL = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PARTIAL)], indirect=True)
async def test_unresolved_cart_clause_keeps_only_the_proven_independent_search(local_app):
    chat = await connect(local_app[0], PARTIAL)
    await chat("Use my home today")
    search = group("search", "Find milk", query="milk")
    unresolved = group("unresolved", "and remove eggs")
    PARTIAL.needs_clarification = True
    PARTIAL.groups = [search, unresolved]
    reply = await chat("Find milk and remove eggs")
    assert "Milk" in reply and "No cart changes" in reply
    assert PARTIAL.search_calls == [("home-id", "milk")]
    assert not PARTIAL.cart_calls and not PARTIAL.writes

    for text, unsupported_source in (
        ("Find milk and only if eggs are available", "and only if eggs are available"),
        ("Find milk and remove eggs today", "and remove eggs"),
        ("Find milk if you can remove eggs", "remove eggs"),
    ):
        PARTIAL.groups = [search, group("unresolved", unsupported_source)]
        reply = await chat(text)
        assert "No cart changes" in reply
        assert PARTIAL.inputs[-1]["message"] == text
    assert PARTIAL.search_calls == [("home-id", "milk")]
    assert not PARTIAL.cart_calls and not PARTIAL.writes


STALE = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, STALE)], indirect=True)
async def test_unaccepted_ambiguous_and_stale_cart_exposures_cannot_authorize_a_write(local_app):
    client, _ = local_app
    chat = await connect(client, STALE)
    await chat("Use my home today")
    view = "Show my cart"
    change = "Can you set that to 3 packs?"

    async def propose():
        STALE.groups = [group(
            "cart_set", change, target="cart_item", target_source="that", quantity=3, unit="packs", quantity_source="3",
        )]
        STALE.cart_check = STALE.groups
        return await chat(change)

    STALE.groups = [group("cart_read", view)]
    STALE.reject_next_reply = True
    await deliver(client, PHONE, view, event="wamid.unaccepted")
    assert (await process(client))["unconfirmed"] == 1
    assert "which pack" in await propose()
    assert STALE.inputs[-1]["cart_item"] is None and not STALE.button

    STALE.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    STALE.groups = [group("cart_read", view)]
    await chat(view)
    assert "which pack" in await propose()
    assert STALE.inputs[-1]["cart_item"] is None and not STALE.button

    STALE.items.pop()
    STALE.groups = [group("cart_read", view)]
    await chat(view)
    STALE.items[0]["quantity"] = 2
    assert "cart changed" in await propose()
    assert not STALE.button

    STALE.groups = [group("cart_read", view)]
    await chat(view)
    assert "3 packs" in await propose()
    code = STALE.button
    STALE.fee = 10
    assert "bill changed" in await chat("", code)
    assert "isn’t current" in await chat("", code)
    assert not STALE.writes
