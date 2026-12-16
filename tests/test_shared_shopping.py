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
        self.actions = []
        self.cart_check = None
        self.cart_check_inputs = []
        self.fee = 5
        self.existing_milk_price = 60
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

    def search_products(self, args):
        response = super().search_products(args)
        data = response.json()
        products = data["result"]["structuredContent"]["data"]["products"]
        if args["query"].lower() == "milk":
            products[0]["variations"][0]["price"]["offerPrice"] = self.existing_milk_price
        return httpx.Response(200, json=data)

    async def handle_async_request(self, request):
        if self.reject_next_reply:
            self.reject_next_reply = False
            return httpx.Response(403)
        return await super().handle_async_request(request)

    def classify(self, request):
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        payload = json.loads(request.content)
        context = json.loads(payload["messages"][-1]["content"])
        assert payload["response_format"] == {"type": "json_object"}
        if "question about the current quantity" in payload["messages"][0]["content"]:
            self.cart_check_inputs.append(context)
            actions = self.cart_check
        else:
            self.inputs.append(context)
            actions = self.actions
        if actions is None:
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"actions": actions}),
        }}]})


def action(kind, source, *, item=None, reference=False, count=None, unit=None):
    evidence = {"kind": kind, "source": source}
    evidence.update({
        key: value for key, value in {
            "item": item, "reference": True if reference else None, "count": count, "unit": unit,
        }.items() if value is not None
    })
    return evidence


class DefaultShopper(SharedShopper):
    shared_shopping_enabled = None


READS = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, READS)], indirect=True)
async def test_unseen_search_and_bill_share_the_typed_webhook_path(local_app):
    chat = await connect(local_app[0], READS)
    await chat("Use my home today")
    READS.actions = [
        action("search", "Look up milk", item="milk"),
        action("cart_read", "and tell me what I owe"),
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
    BATCH.items.append({"spinId": "spin-eggs-6", "skuId": "eggs-6", "quantity": 1})
    add = "Add two more packs of milk"
    replace = "and make eggs three packs"
    bill_request = "and show my bill."
    BATCH.actions = [
        action("cart_add", add, item="milk", unit="packs", count="two"),
        action("cart_set", replace, item="eggs", unit="packs", count="three"),
        action("cart_read", bill_request),
    ]
    BATCH.cart_check = BATCH.actions
    offer = await chat(f"{add} {replace} {bill_request}")
    assert "Milk (1 L)" in offer and "Eggs (1 L)" in offer, offer
    assert BATCH.button and not BATCH.writes
    assert BATCH.cart_check_inputs == BATCH.inputs
    bill = await chat("", BATCH.button)
    assert bill.count("Full total:") == 1 and "Full total: ₹365" in bill
    assert BATCH.writes == [{"selectedAddressId": "home-id", "items": [
        {"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 3},
        {"spinId": "spin-eggs-6", "skuId": "eggs-6", "quantity": 3},
    ]}]


NEGATION = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, NEGATION)], indirect=True)
async def test_prohibited_edit_does_not_block_or_prompt_about_a_cart_read(local_app):
    chat = await connect(local_app[0], NEGATION)
    await chat("Use my home today")
    NEGATION.actions = [
        action("ignore", "Don't change the milk."),
        action("cart_read", "Just show my cart."),
    ]
    reply = await chat("Don't change the milk. Just show my cart.")
    assert "Full total: ₹65" in reply
    assert "clarify" not in reply.lower() and "?" not in reply
    assert NEGATION.cart_calls == ["get_cart"]
    assert not NEGATION.button and not NEGATION.writes


QUANTITY_QUESTION = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, QUANTITY_QUESTION)], indirect=True)
async def test_cart_quantity_question_cannot_become_a_change_offer(local_app):
    shopper = QUANTITY_QUESTION
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.actions = [action("cart_read", "Show my cart")]
    assert "Full total: ₹65" in await chat("Show my cart")

    shopper.items[0]["quantity"] = 2
    question = "Is it three packs?"
    shopper.actions = [action(
        "cart_set", question, reference=True, item="it", unit="packs", count="three",
    )]
    shopper.cart_check = [action("cart_read", question)]
    reply = await chat(question)
    assert shopper.inputs[-1] == {"message": question, "cart_item": "cart_item"}
    assert "Milk (1 L) × 2" in reply and "Full total: ₹125" in reply, reply
    assert shopper.cart_check_inputs == [shopper.inputs[-1]]
    assert shopper.cart_calls == ["get_cart", "get_cart"]
    assert not shopper.button and not shopper.writes
    shopper.actions = [action("cart_read", "Show my cart")]
    assert reply == await chat("Show my cart")


UNCERTAIN_CHANGE = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNCERTAIN_CHANGE)], indirect=True)
async def test_quantity_change_requires_matching_independent_interpretation(local_app):
    shopper = UNCERTAIN_CHANGE
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    request = "Could you make it three packs?"
    change = action(
        "cart_set", request, reference=True, item="it", unit="packs", count="three",
    )
    different_quantity = action(
        "cart_set", request, reference=True, item="it", unit="packs", count="four",
    )
    for checked_actions in (None, [action("unresolved", request)], [different_quantity]):
        shopper.actions = [action("cart_read", "Show my cart")]
        await chat("Show my cart")
        shopper.actions = [change]
        shopper.cart_check = checked_actions
        assert "No cart changes were made." in await chat(request)
        assert not shopper.button and not shopper.writes
    assert shopper.cart_calls == ["get_cart"] * 3


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, FOLLOW_UP)], indirect=True)
async def test_accepted_cart_context_yields_exact_approved_replacement_and_complete_bill(local_app):
    client, _ = local_app
    chat = await connect(client, FOLLOW_UP)
    await chat("Use my home today")
    FOLLOW_UP.actions = [action("cart_read", "What do I owe")]
    assert "Full total: ₹65" in await chat("What do I owe")
    text = "Could you make this pack three packs?"
    FOLLOW_UP.actions = [
        action("cart_set", text, reference=True, item="this", unit="packs", count="three"),
    ]
    FOLLOW_UP.cart_check = [
        action("cart_set", text, reference=True, item="this pack", unit="packs", count="three"),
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
    checked_read = action("search", conditional_read, item="milk")
    checked_read["conditions"] = ["if eggs are available"]
    checked_read["linked"] = True
    UNSAFE.cart_check = [checked_read]
    for source in ("search for milk", conditional_read):
        UNSAFE.actions = [action("search", source, item="milk")]
        assert "No cart changes" in await chat(conditional_read)
    assert not UNSAFE.search_calls

    UNSAFE.actions = [action("cart_read", "Show my cart")]
    await chat("Show my cart")
    request = "Make it three packs only if eggs are available"
    UNSAFE.actions = [action(
        "cart_set", "Make it three packs", reference=True, item="it", unit="packs", count="three",
    )]
    assert "No cart changes" in await chat(request)
    assert UNSAFE.inputs[-1]["cart_item"] == "cart_item" and not UNSAFE.button
    UNSAFE.actions = [action("cart_read", "Show my cart")]
    await chat("Show my cart")
    UNSAFE.actions = [action(
        "cart_set", request, reference=True, item="it", unit="packs", count="three",
    )]
    UNSAFE.cart_check = UNSAFE.actions
    assert "No cart changes" in await chat(request)
    assert not UNSAFE.button and not UNSAFE.writes
    UNSAFE.actions = [action("cart_read", "Show my cart")]
    await chat("Show my cart")
    conditional = action(
        "cart_set", request, reference=True, item="it", unit="packs", count="three",
    )
    conditional["conditions"] = ["only if eggs are available"]
    conditional["linked"] = True
    UNSAFE.actions = [conditional]
    assert "No cart changes" in await chat(request)
    assert not UNSAFE.button and not UNSAFE.writes

    UNSAFE.items[0]["quantity"] = 2
    for text, target_source, checked_kind, checked_target in (
        ("I wouldn’t make it three packs", "it", "unresolved", None),
        ("Could you add three more packs to it", "it", "cart_add", "it"),
        ("Put three packs of bread in my cart", "bread", "cart_add", "bread"),
        ("Make it three packs of bread", "it", "cart_set", "bread"),
    ):
        UNSAFE.actions = [action("cart_read", "Show my cart")]
        await chat("Show my cart")
        UNSAFE.actions = [
            action("cart_set", text, reference=True, item=target_source, unit="packs", count="three"),
        ]
        UNSAFE.cart_check = [action("ignore", text)] if checked_target is None else [
            action(checked_kind, text, reference=checked_target == "it",
                  item=checked_target, unit="packs", count="three"),
        ]
        assert "No cart changes" in await chat(text)
        assert not UNSAFE.button and not UNSAFE.writes


PARTIAL = SharedShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PARTIAL)], indirect=True)
async def test_unresolved_cart_clause_keeps_only_the_proven_independent_search(local_app):
    chat = await connect(local_app[0], PARTIAL)
    await chat("Use my home today")
    search = action("search", "Find milk", item="milk")
    unresolved = action("unresolved", "and remove eggs")
    PARTIAL.actions = [search, unresolved]
    reply = await chat("Find milk and remove eggs")
    assert "Milk" in reply and "No cart changes" in reply
    assert PARTIAL.search_calls == [("home-id", "milk")]
    assert not PARTIAL.cart_calls and not PARTIAL.writes

    for text, unsupported_source in (
        ("Find milk and only if eggs are available", "and only if eggs are available"),
        ("Find milk and remove eggs today", "and remove eggs"),
        ("Find milk if you can remove eggs", "remove eggs"),
    ):
        PARTIAL.actions = [search, action("unresolved", unsupported_source)]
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
        STALE.actions = [action(
            "cart_set", change, reference=True, item="that", unit="packs", count="3",
        )]
        STALE.cart_check = STALE.actions
        return await chat(change)

    STALE.actions = [action("cart_read", view)]
    STALE.reject_next_reply = True
    await deliver(client, PHONE, view, event="wamid.unaccepted")
    assert (await process(client))["unconfirmed"] == 1
    assert "which pack" in await propose()
    assert STALE.inputs[-1]["cart_item"] is None and not STALE.button

    STALE.items.append({"spinId": "spin-eggs-6", "skuId": "eggs-6", "quantity": 1})
    STALE.actions = [action("cart_read", view)]
    await chat(view)
    assert "which pack" in await propose()
    assert STALE.inputs[-1]["cart_item"] is None and not STALE.button

    STALE.items.pop()
    STALE.actions = [action("cart_read", view)]
    await chat(view)
    STALE.items[0]["quantity"] = 2
    assert "cart changed" in await propose()
    assert not STALE.button

    STALE.actions = [action("cart_read", view)]
    await chat(view)
    assert "3 packs" in await propose()
    code = STALE.button
    STALE.fee = 10
    assert "bill changed" in await chat("", code)
    assert "isn’t current" in await chat("", code)
    assert not STALE.writes


PRICE_CHANGE = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PRICE_CHANGE)], indirect=True)
async def test_existing_pack_price_is_rechecked_at_cart_approval(local_app):
    shopper = PRICE_CHANGE
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.actions = [action("cart_add", "Add two packs of milk", item="milk", unit="packs", count="two")]
    shopper.cart_check = shopper.actions
    assert "₹60 per pack" in await chat("Add two packs of milk")
    button = shopper.button
    assert button
    shopper.existing_milk_price = 61
    assert "pack or price changed" in await chat("", button)
    assert shopper.writes == []


READ_ONLY = DefaultShopper()
READ_ONLY.cart_writes_enabled = False


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, READ_ONLY)], indirect=True)
async def test_read_only_worker_keeps_the_bill_requested_with_an_edit(local_app):
    chat = await connect(local_app[0], READ_ONLY)
    await chat("Use my home today")
    READ_ONLY.actions = [
        action("cart_add", "Add two packs of milk", item="milk", unit="packs", count="two"),
        action("cart_read", "and show my bill"),
    ]
    READ_ONLY.cart_check = READ_ONLY.actions
    reply = await chat("Add two packs of milk and show my bill")
    assert "Full total: ₹65" in reply and "To change it, open Swiggy" in reply
    assert READ_ONLY.cart_calls == ["get_cart"] and READ_ONLY.writes == []


CORRECTION = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CORRECTION)], indirect=True)
async def test_only_the_corrected_final_quantity_is_offered_and_applied(local_app):
    chat = await connect(local_app[0], CORRECTION)
    await chat("Use my home today")
    request = "Add two more packs of milk. Actually, set the milk to four packs altogether."
    CORRECTION.actions = [action("cart_set", request, item="milk", unit="packs", count="four")]
    CORRECTION.cart_check = CORRECTION.actions
    assert "1 → 4 packs" in await chat(request)
    assert not CORRECTION.writes
    assert "Full total: ₹245" in await chat("", CORRECTION.button)
    assert CORRECTION.writes == [{"selectedAddressId": "home-id", "items": [
        {"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 4},
    ]}]


PENDING_CATALOG = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PENDING_CATALOG)], indirect=True)
async def test_several_searches_resume_after_a_single_address_choice(local_app):
    shopper = PENDING_CATALOG
    chat = await connect(local_app[0], shopper)
    request = "Look for milk and see if there are eggs."
    shopper.actions = [
        action("search", "Look for milk", item="milk"),
        action("search", "and see if there are eggs.", item="eggs"),
    ]
    shopper.cart_check = shopper.actions
    prompt = await chat(request)
    assert "1. Home" in prompt and "2. Work" in prompt
    assert not shopper.search_calls
    result = await chat("1")
    assert "Milk" in result and "Eggs" in result
    assert shopper.search_calls == [("home-id", "milk"), ("home-id", "eggs")]
    assert shopper.inputs == [{"message": request, "cart_item": None}]
