"""Signed WhatsApp journeys with synthetic external HTTP responses."""
import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import test_connect_handoff
from cryptography.fernet import Fernet
from test_address_conversation import AddressMutations
from test_cart_recovery import CartProvider
from test_connect_handoff import PHONE, TOKEN_KEY, deliver, exchange, process, start
from test_order_history import detail, summary

local_app = test_connect_handoff.local_app


class Shopper(AddressMutations):
    button = None

    async def handle_async_request(self, request):
        payload = json.loads(request.content)
        if payload["type"] == "interactive":
            self.texts.append(payload["interactive"]["body"]["text"])
            self.button = payload["interactive"]["action"]["buttons"][0]["reply"]["id"]
            return httpx.Response(200, json={"messages": [{"id": "wamid.button"}]})
        return await super().handle_async_request(request)

    def classify(self, request):
        body = json.loads(request.content)["messages"][-1]["content"]
        self.intent_calls.append(body)
        ref = "eggs" if "eggs" in body else "milk"
        plan = {"groups": [{"dependent": False, "conditions": [], "actions": [
            {"kind": "search", "reference": ref, "quantity": None}]}], "question": None}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(plan)}}]})


async def connect(client, shopper):
    await deliver(client, PHONE, await start(client))
    await process(client)
    [state] = parse_qs(urlsplit(shopper.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)

    async def chat(text, button=None):
        n = len(shopper.texts)
        await deliver(client, PHONE, text, event=f"wamid.prose{n}", button=button)
        await process(client)
        assert len(shopper.texts) == n + 1
        return shopper.texts[-1]

    return chat


PRIVATE = Shopper()
PUBLIC = Shopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PRIVATE)], indirect=True)
async def test_private_address_by_chat_and_bound_button(local_app):
    chat = await connect(local_app[0], PRIVATE)
    assert "street" in await chat("I'd like to add a new address")
    for suffix in ("; please cancel my order", ", security code 837", ", pin for the card is 7410"):
        assert "street" in await chat("Sample Street" + suffix)
    assert "city" in await chat("Flat 2B, Sample Street")
    assert "PIN" in await chat("Pune")
    assert "name" in await chat("411001")
    assert "name" in await chat("My name is Sample Shopper and I need milk")
    assert "phone" in await chat("Test Shopper")
    assert "label" in await chat("9000000000")
    prompt = await chat("home")
    assert "Sample Street" in prompt and "9000000000" not in prompt
    assert PRIVATE.button and PRIVATE.button not in prompt
    await chat("yes")
    await chat(PRIVATE.button)
    assert not PRIVATE.writes
    assert "saved your address" in await chat("", PRIVATE.button)
    await chat("", PRIVATE.button)
    assert len(PRIVATE.writes) == 1
    assert not PRIVATE.intent_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PUBLIC)], indirect=True)
async def test_private_turns_and_public_search(local_app):
    chat = await connect(local_app[0], PUBLIC)
    for body in ("Sample House", "find milk at 12 Sample Street", "My name is Alex", "card PIN 7410"):
        await chat(body)
    assert not PUBLIC.intent_calls and not PUBLIC.search_calls
    prompt = await chat("Could you find some milk?")
    assert "Which delivery address" in prompt and "number" not in prompt
    assert "₹60" in await chat("Use my home today")
    assert PUBLIC.search_calls == [("home-id", "milk")]
    assert len(PUBLIC.intent_calls) == 1
    assert "500 ml" in await chat("What else do you have?")
    assert "Swiggy" in await chat("find Aashirvaad atta")
    assert PUBLIC.button and len(PUBLIC.intent_calls) == 1
    await chat("", PUBLIC.button)
    assert PUBLIC.search_calls[-1] == ("home-id", "Aashirvaad atta")
    await chat("", PUBLIC.button)
    assert len(PUBLIC.search_calls) == 2

CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CART)], indirect=True)
async def test_named_edit_and_independent_search_preserve_fresh_cart(local_app):
    chat = await connect(local_app[0], CART)
    await chat("Use my home today")
    bill = await chat("What's in my cart?")
    assert "Full total" in bill and "set 1" not in bill
    reply = await chat("Make the milk two and find some eggs")
    assert "Cart updated" in reply and "Eggs" in reply
    assert CART.items[0]["quantity"] == 2
    CART.items[0]["quantity"] = 3
    assert "repeat" in await chat("Remove the milk")
    await chat("Only add bread if you can also get eggs")
    assert CART.cart_calls.count("update_cart") == 1 and "clear_cart" not in CART.cart_calls
    assert "empty" in (await chat("Remove the milk")).lower()
    assert CART.items == []
    both = await chat("Find milk and show my cart")
    assert "empty" in both.lower() and "Milk" in both
    assert CART.search_calls[-1] == ("home-id", "milk")


DELETE = Shopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, DELETE)], indirect=True)
async def test_named_deletion_rejects_old_button_after_cancel_and_reconnect(local_app):
    client, pool = local_app
    chat = await connect(client, DELETE)
    prompt = await chat("Please delete my work address")
    assert "Work" in prompt and DELETE.button
    first = DELETE.button
    await chat("cancel")
    await chat("Delete my home address")
    second = DELETE.button
    assert second != first
    await chat("", first)
    await deliver(client, PHONE, await start(client), event="wamid.new-account")
    await process(client)
    [state] = parse_qs(urlsplit(DELETE.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)
    DELETE.calls.clear()  # The scripted token endpoint issued fresh credentials.
    await chat("", second)
    assert not DELETE.writes and not DELETE.intent_calls
    await chat("Delete my home address")
    await pool.execute("UPDATE shopping_state SET session_saved_at=now()-interval '2 hours', "
                       "session_expires_at=now()-interval '1 hour'")
    await chat("", DELETE.button)
    assert not DELETE.writes
    await chat("Delete my work address")
    await chat("", DELETE.button)
    assert DELETE.writes == [{"name": "delete_address", "arguments": {"addressId": "work-id"}}]


class CartButtons(CartProvider):
    button = None
    price = 35
    size = "500 ml"
    eggs = True
    expire_next_read = False

    def get_cart(self, request):
        if self.expire_next_read and json.loads(request.content).get("params", {}).get("name") == "get_cart":
            self.expire_next_read = False
            return httpx.Response(401)
        if str(request.url).endswith("/auth/token") and "refresh" in self.calls:
            assert json.loads(request.content)["refresh_token"] == "rotated-refresh"
            return httpx.Response(200, json={"access_token": "refreshed-access",
                "refresh_token": "rotated-refresh", "token_type": "Bearer", "expires_in": 3600})
        return super().get_cart(request)

    def search_products(self, args):
        data = super().search_products(args).json()
        products = data["result"]["structuredContent"]["data"]["products"]
        if args["query"].startswith("milk"):
            products[1]["variations"][0]["price"]["offerPrice"] = self.price
            products[1]["variations"][0]["quantityDescription"] = self.size
        if args["query"] == "eggs" and not self.eggs:
            products.clear()
        return httpx.Response(200, json=data)

    async def handle_async_request(self, request):
        payload = json.loads(request.content)
        if payload["type"] == "interactive":
            self.texts.append(payload["interactive"]["body"]["text"])
            self.button = payload["interactive"]["action"]["buttons"][0]["reply"]["id"]
            return httpx.Response(200, json={"messages": [{"id": "wamid.cart-button"}]})
        return await super().handle_async_request(request)


BASKET = CartButtons()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, BASKET)], indirect=True)
async def test_conditional_add_and_clear_require_fresh_bound_choices(local_app):
    chat = await connect(local_app[0], BASKET)
    await chat("Use my home today")
    await chat("Only add milk 500 ml if you can also get dragonfruit")
    assert not BASKET.button and "update_cart" not in BASKET.cart_calls
    offer = await chat("Only add milk 500 ml if you can also get eggs")
    assert "500 ml" in offer and "₹35" in offer and BASKET.button
    BASKET.eggs = False
    assert "unchanged" in await chat("", BASKET.button)
    BASKET.eggs = True
    await chat("Add milk 500 ml")
    BASKET.price = 45
    assert "changed" in await chat("", BASKET.button)
    assert "update_cart" not in BASKET.cart_calls
    await chat("Add milk 500 ml")
    first = BASKET.button
    BASKET.items[0]["quantity"] = 3
    assert "changed" in await chat("", first)
    assert "update_cart" not in BASKET.cart_calls
    await chat("Add milk 500 ml")
    second = BASKET.button
    assert second != first
    assert "Cart updated" in await chat("", second)
    await chat("", second)
    assert BASKET.cart_calls.count("update_cart") == 1
    assert [(x["skuId"], x["quantity"]) for x in BASKET.items] == [("milk-1", 3), ("milk-500", 1)]
    await chat("Please empty my cart")
    clear = BASKET.button
    await chat("yes")
    assert "clear_cart" not in BASKET.cart_calls
    await chat("Please empty my cart")
    assert "empty" in (await chat("", BASKET.button)).lower()
    await chat("", clear)
    assert BASKET.cart_calls.count("clear_cart") == 1

MIXED = Shopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MIXED)], indirect=True)
async def test_private_reply_separates_an_independent_product_search(local_app):
    chat = await connect(local_app[0], MIXED)
    await chat("Use my home today")
    await chat("Add a delivery address")
    reply = await chat("Flat 2B, Sample Street, and find milk")
    assert "city" in reply and "₹60" in reply
    assert MIXED.search_calls == [("home-id", "milk")]
    assert not MIXED.intent_calls and not MIXED.writes
    assert "PIN" in await chat("Pune")


SHOWN = CartButtons()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SHOWN)], indirect=True)
async def test_select_custom_address_and_add_exact_shown_pack(local_app):
    SHOWN.saved = [("home-id", "Family House"), ("work-id", "Studio")]
    chat = await connect(local_app[0], SHOWN)
    assert "Family House" in await chat("Find milk")
    lead = await chat("Use Family House today")
    assert "₹60" in lead and "add 1" not in lead
    more = await chat("What else do you have?")
    assert "500 ml" in more and "keep 1" not in more
    assert "Which" in await chat("Add that one")
    assert not SHOWN.button
    assert "₹35" in await chat("Add Farm Milk (500 ml)")
    assert SHOWN.button
    SHOWN.expire_next_read = True
    assert "updated" in await chat("", SHOWN.button)
    assert SHOWN.items[-1]["skuId"] == "milk-500"

COMBINED = CartButtons()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, COMBINED)], indirect=True)
async def test_independent_search_and_cart_choice_and_stale_legacy_edit(local_app):
    client, _ = local_app
    chat = await connect(client, COMBINED)
    await chat("Use home today")
    both = await chat("Find milk and eggs")
    assert "Milk" in both and "Eggs" in both
    prompt = await chat("Add milk and find eggs")
    assert "Eggs" in prompt and "Milk" in prompt and COMBINED.button
    assert "update_cart" not in COMBINED.cart_calls
    await chat("", COMBINED.button)
    assert COMBINED.cart_calls.count("update_cart") == 1
    await chat("Empty my cart")
    stale = COMBINED.button
    await deliver(client, PHONE, await start(client), event="wamid.rotate")
    await process(client)
    [state] = parse_qs(urlsplit(COMBINED.texts[-1].split()[-1]).query)["state"]
    assert (await client.get("/", params={"state": state, "code": "valid"})).status_code == 200
    await process(client)
    await chat("", stale)
    assert "clear_cart" not in COMBINED.cart_calls

class OrderReads(Shopper):
    def handle(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "get_orders":
            active = params["arguments"]["activeOnly"]
            order = summary()
            if active:
                order.update(isActive=True, status="PACKED", currentStatus="PACKED")
            data = {"orders": [order], "hasMore": False}
        elif params.get("name") == "get_delivery_status":
            assert params["arguments"] == {"orderId": "provider-order-secret", "addressId": "provider-address-secret"}
            return httpx.Response(403)
        elif params.get("name") == "get_order_details":
            assert params["arguments"] == {"orderId": "provider-order-secret"}
            data = detail()
        else:
            return super().handle(request)
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": data}})


ORDERS = OrderReads()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, ORDERS)], indirect=True)
async def test_history_status_and_payment_are_separate(local_app):
    chat = await connect(local_app[0], ORDERS)
    previous = await chat("What did I order last time?")
    assert "Milk 1 L" in previous and "provider-order-secret" not in previous
    active = await chat("Where is my delivery?")
    assert "Packed" in active and "ETA" in active and "provider-order-secret" not in active
    assert "checkout" in (await chat("I'd like to pay by UPI")).lower()
    await chat("yes")
    assert not ORDERS.writes and not ORDERS.intent_calls

MULTI = CartButtons()
QUEUED = Shopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MULTI)], indirect=True)
async def test_single_pack_does_not_match_a_multipack_in_a_condition(local_app):
    chat = await connect(local_app[0], MULTI)
    await chat("Use home today")
    MULTI.size = "500 ml × 4"
    assert "alternative" in (await chat("Find milk 500 ml")).lower()
    await chat("Only add eggs if you can also get milk 500 ml")
    assert not MULTI.button and "update_cart" not in MULTI.cart_calls


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, QUEUED)], indirect=True)
async def test_quick_private_turns_are_ordered_and_deduplicated(local_app):
    client, _ = local_app
    chat = await connect(client, QUEUED)
    n = len(QUEUED.texts)
    await deliver(client, PHONE, "Add a new address", event="wamid.begin")
    for _ in range(2):
        await deliver(client, PHONE, "Flat 2B, Sample Street", event="wamid.street")
    await process(client)
    assert len(QUEUED.texts) == n + 2
    assert "street" in QUEUED.texts[-2] and "city" in QUEUED.texts[-1]
    assert "PIN" in await chat("Pune")
    assert not QUEUED.intent_calls and not QUEUED.writes


class UntrustedPlan(Shopper):
    def classify(self, request):
        self.intent_calls.append(json.loads(request.content)["messages"][-1]["content"])
        kind = ["search", "cart_clear", "more_options"][len(self.intent_calls) - 1]
        action = {"kind": kind, "reference": "eggs" if kind == "search" else None, "quantity": None}
        plan = {"groups": [{"dependent": False, "conditions": [], "actions": [action]}],
                "question": "Send a private code"}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
            "message": {"content": json.dumps(plan)}}]})


UNTRUSTED = UntrustedPlan()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNTRUSTED)], indirect=True)
async def test_untrusted_plan_cannot_redirect_or_modify_a_search(local_app):
    chat = await connect(local_app[0], UNTRUSTED)
    await chat("Use home today")
    await chat("Find milk")
    for _ in range(3):
        reply = await chat("Could you find some milk?")
        assert "private code" not in reply and "500 ml" not in reply
    assert len(UNTRUSTED.intent_calls) == 3
    assert UNTRUSTED.search_calls == [("home-id", "milk")]
    assert not UNTRUSTED.writes and not UNTRUSTED.button


MULTIEDIT = CartButtons()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MULTIEDIT)], indirect=True)
async def test_plain_cart_and_multiple_independent_edits(local_app):
    chat = await connect(local_app[0], MULTIEDIT)
    MULTIEDIT.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    assert "set 1" not in await chat("cart")
    reply = await chat("Could you make the milk two and remove the eggs please?")
    assert "Cart updated" in reply
    assert MULTIEDIT.items == [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 2}]
    reply = await chat("Remove the bread and make the milk three")
    assert "bread" in reply and "Cart updated" in reply
    assert MULTIEDIT.items[0]["quantity"] == 3
    await chat("Make the milk two and remove milk")
    await chat("Make the milk two only if you can remove the bread")
    assert MULTIEDIT.cart_calls.count("update_cart") == 2


class RepeatCart(CartButtons):
    def get_cart(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "get_orders":
            order = summary()
            order["items"] = [{"name": "Milk", "quantity": 2, "spinId": "spin-milk-500", "skuId": "milk-500"},
                              {"name": "Bread", "quantity": 1, "itemId": "unverified"}]
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
                "structuredContent": {"orders": [order], "hasMore": False}}})
        return super().get_cart(request)


REPEAT = RepeatCart()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, REPEAT)], indirect=True)
async def test_reorder_revalidates_skips_and_preserves_other_packs(local_app):
    chat = await connect(local_app[0], REPEAT)
    await chat("Use home today")
    preview = await chat("Can you reorder my last order?")
    assert "₹35" in preview and "Skipped" in preview and "Bread" in preview
    assert "spin-" not in preview and "update_cart" not in REPEAT.cart_calls
    REPEAT.price = 41
    assert "changed" in await chat("", REPEAT.button)
    assert "update_cart" not in REPEAT.cart_calls
    assert "₹41" in await chat("Buy my last order again")
    button = REPEAT.button
    assert "Cart updated" in await chat("", button)
    await chat("", button)
    assert REPEAT.cart_calls.count("update_cart") == 1
    assert [(x["skuId"], x["quantity"]) for x in REPEAT.items] == [("milk-1", 1), ("milk-500", 2)]


class SettingsShopper(Shopper):
    def handle(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "get_orders":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
                "structuredContent": {"orders": [], "hasMore": False}}})
        return super().handle(request)


SETTINGS = SettingsShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SETTINGS)], indirect=True)
async def test_settings_and_erasure_are_local_and_require_consent(local_app):
    from pathlib import Path

    client, db = local_app
    await db.execute(Path("db/local-privacy.sql").read_text(encoding="utf-8"))
    chat = await connect(client, SETTINGS)
    await chat("Remember that I prefer brown rice")
    assert "brown rice" in await chat("Show my preferences")
    assert "off" in await chat("Stop sending updates")
    await chat("Delete what you’ve saved about me")
    stale = SETTINGS.button
    await chat("Cancel")
    await chat("", stale)
    assert await db.fetchval("SELECT COUNT(*) FROM swiggy_connections") == 1
    await chat("Delete my data")
    assert "disconnected" in await chat("", SETTINGS.button)
    for table in ("swiggy_connections", "shopping_inbox", "shopper_preferences", "shopping_state", "shopper_consent"):
        assert await db.fetchval(f"SELECT COUNT(*) FROM {table}") == 0
    assert not SETTINGS.intent_calls and not SETTINGS.writes


class GoToShopper(CartButtons):
    def get_cart(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "your_go_to_items":
            assert params["arguments"] == {"addressId": "home-id"}
            data = self.search_products({"query": "milk", "addressId": "home-id"}).json()["result"]["structuredContent"]["data"]
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": data}})
        return super().get_cart(request)


GOTO = GoToShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, GOTO)], indirect=True)
async def test_go_to_items_show_live_packs_without_changing_cart(local_app):
    chat = await connect(local_app[0], GOTO)
    await chat("Use home today")
    reply = await chat("Show my frequently ordered items")
    assert "Milk" in reply and "₹" in reply
    assert "spin-" not in reply and "update_cart" not in GOTO.cart_calls
    assert "Add" in await chat("Add Farm Milk (500 ml)")
    assert "updated" in await chat("", GOTO.button)
    assert GOTO.cart_calls.count("update_cart") == 1


class SuggestionsShopper(GoToShopper):
    def get_cart(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "get_orders":
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
                "structuredContent": {"orders": [{**summary(), "items": [{"name": "Milk", "quantity": 1, "spinId": "spin-milk-1", "skuId": "milk-1"}]}], "hasMore": False}}})
        return super().get_cart(request)


SUGGEST = SuggestionsShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SUGGEST)], indirect=True)
async def test_history_suggestions_require_consent_and_use_current_offers(local_app):
    from pathlib import Path

    client, db = local_app
    await db.execute(Path("db/local-privacy.sql").read_text(encoding="utf-8"))
    chat = await connect(client, SUGGEST)
    await chat("Use home today")
    assert "past orders" in await chat("Suggest groceries from my past orders")
    assert not SUGGEST.search_calls
    await chat("", SUGGEST.button)
    reply = await chat("Suggest groceries from my past orders")
    assert "Milk" in reply and "₹" in reply and "provider-order-secret" not in reply
    assert "update_cart" not in SUGGEST.cart_calls
    await chat("Turn off personalization")
    assert "off" in await chat("Suggest groceries from my past orders")


class ManyOrders(OrderReads):
    def handle(self, request):
        params = json.loads(request.content).get("params", {})
        if params.get("name") == "get_orders":
            orders = [summary("one"), summary("two")]
            for order in orders:
                order.update(isActive=True, status="PACKED", currentStatus="PACKED")
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {
                "structuredContent": {"orders": orders, "hasMore": False}}})
        if params.get("name") == "get_delivery_status":
            return httpx.Response(403)
        return super().handle(request)


MANY_ORDERS = ManyOrders()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MANY_ORDERS)], indirect=True)
async def test_ambiguous_tracking_followup_keeps_tracking_context(local_app):
    chat = await connect(local_app[0], MANY_ORDERS)
    assert "Which delivery" in await chat("Where is my delivery?")
    reply = await chat("the second one")
    assert "Packed" in reply and "ETA" in reply


class MixedReads(CartProvider):
    def __init__(self):
        super().__init__()
        self.intent_calls = []
        self.intent_transport = httpx.MockTransport(self.classify)
        self.fail_tool = None

    def get_cart(self, request):
        if json.loads(request.content).get("params", {}).get("name") == self.fail_tool and self.fail_tool:
            return httpx.Response(503)
        return super().get_cart(request)

    def classify(self, request):
        text = json.loads(request.content)["messages"][-1]["content"].lower()
        self.intent_calls.append(text)
        actions = [action for term, action in (
            ("milk", {"kind": "search", "reference": "milk", "quantity": None}),
            ("cart", {"kind": "cart_read", "reference": None, "quantity": None}),
            ("addresses", {"kind": "address_list", "reference": None, "quantity": None}),
            ("other options", {"kind": "more_options", "reference": None, "quantity": None}),
        ) if term in text]
        actions.sort(key=lambda action: text.index({
            "search": "milk", "cart_read": "cart", "address_list": "addresses", "more_options": "other options",
        }[action["kind"]]))
        plan = {"groups": [{"dependent": False, "conditions": [], "actions": [a]} for a in actions], "question": None}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(plan)}}]})


MIXED_READS = MixedReads()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MIXED_READS)], indirect=True)
async def test_independent_model_reads_are_each_answered(local_app):
    chat = await connect(local_app[0], MIXED_READS)
    await chat("Use home today")
    for request in ("Could you check my cart and show my addresses?", "Show my addresses and check my cart"):
        reply = await chat(request)
        assert "Full total" in reply and "Work" in reply
    assert "Available matches" not in await chat("Do you have other options?")
    reply = await chat("Could you find milk and show my addresses and check my cart?")
    assert "Best match: Farm Milk" in reply and "Home" in reply and "Work" in reply and "Full total" in reply
    reply = await chat("Show other options and check my cart")
    assert "Available matches" in reply and "500 ml" in reply and "Full total" in reply
    reply = await chat("Find milk and show my addresses")
    assert "Best match: Farm Milk" in reply and "Saved addresses: Home, Work" in reply
    assert ("home-id", "show my addresses") not in MIXED_READS.search_calls
    reply = await chat("Find milk and show my cart and my addresses")
    assert "Best match: Farm Milk" in reply and "Saved addresses: Home, Work" in reply and "Full total" in reply
    await chat("Find milk and eggs")
    for wording in ("Show other options and check my cart", "Any other options?"):
        reply = await chat(wording)
        assert "Which product" in reply and "Available matches" not in reply
    assert "Full total" in await chat("Show other options and check my cart")
    assert MIXED_READS.cart_calls == ["get_cart"] * 7


NO_MODEL_MIXED_READS = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, NO_MODEL_MIXED_READS)], indirect=True)
async def test_search_shortcut_does_not_send_a_compound_shopper_request_as_a_product(local_app):
    chat = await connect(local_app[0], NO_MODEL_MIXED_READS)
    await chat("Use home today")
    reply = await chat("Find milk and show my addresses")
    assert "Best match: Farm Milk" in reply and "Which should I check next" in reply
    assert NO_MODEL_MIXED_READS.search_calls == [("home-id", "milk")]


FAILED_MIXED_READ = MixedReads()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, FAILED_MIXED_READ)], indirect=True)
async def test_independent_result_survives_a_provider_failure_and_cart_read_keeps_its_revision(local_app):
    chat = await connect(local_app[0], FAILED_MIXED_READ)
    await chat("Use home today")
    FAILED_MIXED_READ.fail_tool = "get_cart"
    reply = await chat("Could you check my cart and show my addresses?")
    assert "Saved addresses: Home, Work" in reply and "couldn’t verify your cart" in reply
    FAILED_MIXED_READ.fail_tool = "get_addresses"
    reply = await chat("Could you find milk and show my cart?")
    assert "Full total" in reply and "couldn’t check your product options" in reply
    FAILED_MIXED_READ.fail_tool = None
    assert "Cart updated" in await chat("Make the milk two")



CURLY_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CURLY_CART)], indirect=True)
async def test_cart_question_with_typographic_apostrophe(local_app):
    chat = await connect(local_app[0], CURLY_CART)
    reply = await chat("What’s in my cart?")
    assert "Swiggy cart" in reply and "Milk" in reply
    assert "What grocery should I look for?" not in reply
    assert "update_cart" not in CURLY_CART.cart_calls

RELATIVE_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, RELATIVE_CART)], indirect=True)
async def test_ambiguous_relative_cart_edit_asks_for_item(local_app):
    chat = await connect(local_app[0], RELATIVE_CART)
    RELATIVE_CART.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    bill = await chat("What’s in my cart?")
    assert "Milk" in bill and "Eggs" in bill

    reply = await chat("increase it by 2")

    assert "Which cart item" in reply
    assert RELATIVE_CART.cart_calls == ["get_cart"]
    assert not RELATIVE_CART.search_calls


LOCKED_RELATIVE_CART = CartProvider()
LOCKED_RELATIVE_CART.cart_writes_enabled = False


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, LOCKED_RELATIVE_CART)], indirect=True)
async def test_locked_relative_cart_edit_can_still_ask_for_item(local_app):
    chat = await connect(local_app[0], LOCKED_RELATIVE_CART)
    LOCKED_RELATIVE_CART.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    await chat("What’s in my cart?")

    assert "Which cart item" in await chat("increase it by 2")
    assert "To change it, open Swiggy" in await chat("increase the eggs by 2")
    assert "update_cart" not in LOCKED_RELATIVE_CART.cart_calls


SINGLE_RELATIVE_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SINGLE_RELATIVE_CART)], indirect=True)
async def test_relative_cart_edit_uses_the_verified_item_and_current_quantity(local_app):
    chat = await connect(local_app[0], SINGLE_RELATIVE_CART)
    await chat("Use home today")
    await chat("What’s in my cart?")
    assert "Eggs" in await chat("Add eggs")
    old_confirmation = SINGLE_RELATIVE_CART.button
    assert old_confirmation
    assert "Which cart item" in await chat("Increase it by 2")
    await chat("", old_confirmation)
    SINGLE_RELATIVE_CART.items[0]["quantity"] = 4
    assert "repeat" in await chat("Increase milk by 2")
    assert "update_cart" not in SINGLE_RELATIVE_CART.cart_calls

    assert "Cart updated" in await chat("Increase milk by 2")
    assert SINGLE_RELATIVE_CART.items[0]["quantity"] == 6
    assert SINGLE_RELATIVE_CART.cart_calls.count("update_cart") == 1

    SINGLE_RELATIVE_CART.items.append({"spinId": "spin-eggs", "skuId": "eggs", "quantity": 1})
    await chat("What’s in my cart?")
    assert "Cart updated" in await chat("Could you increase the eggs by two?")
    assert [item["quantity"] for item in SINGLE_RELATIVE_CART.items] == [6, 3]
    assert SINGLE_RELATIVE_CART.cart_calls.count("update_cart") == 2


    assert "Cart updated" in await chat("Decrease milk by two")
    assert [item["quantity"] for item in SINGLE_RELATIVE_CART.items] == [4, 3]

    assert "Choose 1 to 99" in await chat("Reduce eggs by 3")
    assert "Choose 1 to 99" in await chat("Increase milk by 99")
    assert [item["quantity"] for item in SINGLE_RELATIVE_CART.items] == [4, 3]
    assert SINGLE_RELATIVE_CART.cart_calls.count("update_cart") == 3

    assert "unchanged" in await chat("Reduce milk by 99 and increase milk by 2")
    assert "unchanged" in await chat("Increase milk by 2 and reduce milk by 99")
    assert SINGLE_RELATIVE_CART.cart_calls.count("update_cart") == 3

    reply = await chat("Remove milk and increase it by 2 and find eggs")
    assert "Which cart item" in reply and "Eggs" in reply
    assert [item["quantity"] for item in SINGLE_RELATIVE_CART.items] == [4, 3]
    assert SINGLE_RELATIVE_CART.cart_calls.count("update_cart") == 3

CONTEXTUAL_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CONTEXTUAL_CART)], indirect=True)
async def test_relative_cart_followup_edits_the_exact_single_pack(local_app):
    chat = await connect(local_app[0], CONTEXTUAL_CART)
    CONTEXTUAL_CART.items = [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": 2}]
    assert "Milk (500 ml)" in await chat("What’s in my cart?")

    reply = await chat("Could you increase it by two?")
    assert "Cart updated" in reply and "500 ml" in reply
    assert CONTEXTUAL_CART.items == [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": 4}]
    assert CONTEXTUAL_CART.cart_calls.count("update_cart") == 1

    for wording, quantity in (("Decrease it by one", 3), ("Make it 5", 5), ("Set it to two", 2)):
        await chat("Show my bill")
        result = await chat(wording)
        assert "Cart updated" in result, (wording, result)
        assert CONTEXTUAL_CART.items == [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": quantity}]

    await chat("What’s in my cart?")
    assert "Which cart item" in await chat("Remove it")
    assert CONTEXTUAL_CART.cart_calls.count("update_cart") == 4


MIXED_CONTEXT_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MIXED_CONTEXT_CART)], indirect=True)
async def test_contextual_cart_edit_keeps_independent_search_and_blocks_linked_edit(local_app):
    chat = await connect(local_app[0], MIXED_CONTEXT_CART)
    MIXED_CONTEXT_CART.items = [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": 2}]
    await chat("Use home today")
    assert "Milk (500 ml)" in await chat("What’s in my cart?")

    reply = await chat("Increase it by two only if eggs are available")
    assert "Cart updated" not in reply
    assert MIXED_CONTEXT_CART.items == [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": 2}]
    assert "update_cart" not in MIXED_CONTEXT_CART.cart_calls

    assert "Milk (500 ml)" in await chat("Show my bill")
    reply = await chat("Could you increase it by two and find some eggs?")
    assert "Cart updated" in reply and "Milk (500 ml)" in reply and "Eggs" in reply
    assert MIXED_CONTEXT_CART.items == [{"spinId": "spin-milk-500", "skuId": "milk-500", "quantity": 4}]
    assert MIXED_CONTEXT_CART.cart_calls.count("update_cart") == 1
    assert MIXED_CONTEXT_CART.search_calls == [("home-id", "eggs")]


class FailCartReply(CartProvider):
    failures = 0

    async def handle_async_request(self, request):
        body = json.loads(request.content)
        if body.get("text", {}).get("body", "").startswith("Swiggy cart"):
            self.failures += 1
            return httpx.Response(503)
        return await super().handle_async_request(request)


UNCONFIRMED_CONTEXT_CART = FailCartReply()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNCONFIRMED_CONTEXT_CART)], indirect=True)
async def test_unconfirmed_cart_reply_cannot_authorize_an_unnamed_edit(local_app):
    client, _ = local_app
    chat = await connect(client, UNCONFIRMED_CONTEXT_CART)
    await deliver(client, PHONE, "What’s in my cart?", event="wamid.undelivered-cart")
    await process(client)
    assert UNCONFIRMED_CONTEXT_CART.failures == 1

    assert "Which cart item" in await chat("Increase it by 2")
    assert UNCONFIRMED_CONTEXT_CART.cart_calls == ["get_cart"]


STALE_CONTEXT_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, STALE_CONTEXT_CART)], indirect=True)
async def test_stale_unnamed_cart_edit_does_not_guess_a_replacement_pack(local_app):
    chat = await connect(local_app[0], STALE_CONTEXT_CART)
    assert "Milk (1 L)" in await chat("What’s in my cart?")
    # Swiggy substituted a different pack with the same visible label.
    STALE_CONTEXT_CART.items = [{"spinId": "spin-milk-sub", "skuId": "milk-sub", "quantity": 1}]

    assert "cart changed" in await chat("Increase it by 2")
    assert "Which cart item" in await chat("Increase it by 2")
    assert STALE_CONTEXT_CART.cart_calls == ["get_cart", "get_cart"]
    assert STALE_CONTEXT_CART.items[0]["quantity"] == 1


NOT_CURRENT_CONTEXT = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, NOT_CURRENT_CONTEXT)], indirect=True)
async def test_cart_reference_ignored_after_other_reply_or_combined_cart_and_product_read(local_app):
    chat = await connect(local_app[0], NOT_CURRENT_CONTEXT)
    await chat("Use home today")
    await chat("What’s in my cart?")
    assert "Eggs" in await chat("Find eggs")
    assert "Which cart item" in await chat("Increase it by 2")

    reply = await chat("Find eggs and show my cart")
    assert "Eggs" in reply and "Full total" in reply
    assert "Which cart item" in await chat("Make it two")

    await chat("What’s in my cart?")
    await chat("Help")
    assert "Which cart item" in await chat("Decrease it by one")
    assert NOT_CURRENT_CONTEXT.cart_calls == ["get_cart"] * 3


class BeforeCartAccepted(CartProvider):
    before_accept = None

    async def handle_async_request(self, request):
        body = json.loads(request.content)
        if body.get("text", {}).get("body", "").startswith("Swiggy cart") and self.before_accept:
            action, self.before_accept = self.before_accept, None
            await action()
        return await super().handle_async_request(request)


QUEUED_CONTEXT_CART = BeforeCartAccepted()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, QUEUED_CONTEXT_CART)], indirect=True)
async def test_unnamed_edit_received_before_meta_accepted_cart_reply_cannot_write(local_app):
    client, _ = local_app
    chat = await connect(client, QUEUED_CONTEXT_CART)

    async def send_early():
        await deliver(client, PHONE, "Increase it by 2", event="wamid.before-accepted-cart")

    QUEUED_CONTEXT_CART.before_accept = send_early
    assert "Milk" in await chat("What’s in my cart?")
    await process(client)
    assert "Which cart item" in QUEUED_CONTEXT_CART.texts[-1]
    assert QUEUED_CONTEXT_CART.cart_calls == ["get_cart"]


MODEL_CONTEXT_CART = MixedReads()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, MODEL_CONTEXT_CART)], indirect=True)
async def test_cart_followup_can_use_a_sole_grounded_model_cart_read(local_app):
    chat = await connect(local_app[0], MODEL_CONTEXT_CART)
    assert "Full total" in await chat("Could you check my cart for me?")
    assert len(MODEL_CONTEXT_CART.intent_calls) == 1

    assert "Cart updated" in await chat("Set it to two")
    assert MODEL_CONTEXT_CART.items[0]["quantity"] == 2
    assert len(MODEL_CONTEXT_CART.intent_calls) == 1


UNREADABLE_INTERVENING_CART = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, UNREADABLE_INTERVENING_CART)], indirect=True)
async def test_unreadable_intervening_turn_does_not_reuse_cart_reference(local_app):
    client, db = local_app
    chat = await connect(client, UNREADABLE_INTERVENING_CART)
    await chat("What’s in my cart?")
    await deliver(client, PHONE, "Find eggs", event="wamid.unreadable-intervening")
    await db.execute("UPDATE shopping_inbox SET encrypted_message = $1 WHERE event_id = $2",
                     b"unreadable-envelope", "wamid.unreadable-intervening")
    await process(client)

    assert "Which cart item" in await chat("Increase it by 2")
    assert UNREADABLE_INTERVENING_CART.cart_calls == ["get_cart"]


AGED_CONTEXT = CartProvider()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, AGED_CONTEXT)], indirect=True)
async def test_expired_notice_and_reconnected_account_cannot_authorize_unnamed_edit(local_app):
    client, db = local_app
    chat = await connect(client, AGED_CONTEXT)
    await chat("What’s in my cart?")
    cipher = Fernet(TOKEN_KEY.encode())
    # Age the short-lived acceptance proof without changing the inbox's prior turn.
    session = json.loads(cipher.decrypt(await db.fetchval("SELECT encrypted_session FROM shopping_state")))
    session["cart_reference"]["accepted_at"] = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
    await db.execute("UPDATE shopping_state SET encrypted_session = $1", cipher.encrypt(json.dumps(session).encode()))
    assert "Which cart item" in await chat("Increase it by 2")

    await chat("What’s in my cart?")
    # Simulate a credential generation change while retaining the same provider cart.
    tokens = json.loads(cipher.decrypt(await db.fetchval("SELECT encrypted_tokens FROM swiggy_connections")))
    tokens["cart_generation"] = "c" * 32 if tokens["cart_generation"] != "c" * 32 else "a" * 32
    await db.execute("UPDATE swiggy_connections SET encrypted_tokens = $1", cipher.encrypt(json.dumps(tokens).encode()))
    assert "cart changed" in await chat("Make it 2")
    assert AGED_CONTEXT.cart_calls == ["get_cart"] * 3
    assert AGED_CONTEXT.items[0]["quantity"] == 1
