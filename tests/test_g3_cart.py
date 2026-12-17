"""Direct single-pack changes through the signed WhatsApp route."""

import json

import httpx
import pytest
import test_connect_handoff
from test_connect_handoff import PHONE, deliver, exchange, process
from test_prose import connect
from test_shared_shopping import DefaultShopper, action

local_app = test_connect_handoff.local_app
SHOPPER = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SHOPPER)], indirect=True)
async def test_clear_named_quantity_change_updates_once_and_returns_bill_without_tap(local_app):
    chat = await connect(local_app[0], SHOPPER)
    await chat("Use my home today")
    SHOPPER.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    request = "Make milk three packs"
    SHOPPER.actions = [action("cart_set", request, item="milk", count="three", unit="packs")]
    SHOPPER.cart_check = SHOPPER.actions

    event = f"wamid.prose{len(SHOPPER.texts)}"
    reply = await chat(request)

    assert "Full total: ₹185" in reply
    assert SHOPPER.button is None
    assert SHOPPER.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 3}],
    }]
    await deliver(local_app[0], PHONE, request, event=event)
    await process(local_app[0])
    assert len(SHOPPER.writes) == 1


PRICIER = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PRICIER)], indirect=True)
async def test_higher_shown_price_still_requires_a_tap(local_app):
    chat = await connect(local_app[0], PRICIER)
    await chat("Use my home today")
    PRICIER.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    PRICIER.existing_milk_price = 61
    request = "Make milk three packs"
    PRICIER.actions = [action("cart_set", request, item="milk", count="three", unit="packs")]
    PRICIER.cart_check = PRICIER.actions

    reply = await chat(request)
    assert "₹61 per pack" in reply and PRICIER.button and not PRICIER.writes
    assert "Full total: ₹185" in await chat("", PRICIER.button)
    assert len(PRICIER.writes) == 1


MISREAD = {
    wording: shopper for wording, shopper in (
        ("Is milk three packs?", DefaultShopper()),
        ("Add three packs of milk", DefaultShopper()),
        ("Make milk three packs tomorrow", DefaultShopper()),
    )
}


@pytest.mark.asyncio
@pytest.mark.parametrize(("request_text", "local_app"), [
    (wording, (exchange, shopper)) for wording, shopper in MISREAD.items()
], indirect=["local_app"])
async def test_matching_but_unverified_proposals_do_not_write_directly(local_app, request_text):
    shopper = MISREAD[request_text]
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.actions = [action("cart_set", request_text, item="milk", count="three", unit="packs")]
    shopper.cart_check = shopper.actions

    await chat(request_text)
    assert not shopper.writes


REMOVAL = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, REMOVAL)], indirect=True)
async def test_specific_pack_removal_leaves_the_other_pack_and_shows_bill(local_app):
    REMOVAL.items.append({"spinId": "spin-eggs", "skuId": "eggs-6", "quantity": 1})
    chat = await connect(local_app[0], REMOVAL)
    await chat("Use my home today")
    request = "Remove milk from my cart"
    REMOVAL.actions = [action("cart_remove", request, item="milk")]
    REMOVAL.cart_check = REMOVAL.actions

    reply = await chat(request)

    assert "Full total:" in reply and "Eggs" in reply and REMOVAL.button is None
    assert REMOVAL.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-eggs", "skuId": "eggs-6", "quantity": 1}],
    }]


CATALOG_ADD = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CATALOG_ADD)], indirect=True)
async def test_add_one_pack_from_the_accepted_catalog_reply_uses_exact_seen_sku(local_app):
    chat = await connect(local_app[0], CATALOG_ADD)
    await chat("Use my home today")
    CATALOG_ADD.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    request = "Add a pack of that one"
    CATALOG_ADD.actions = [{
        "kind": "cart_add", "source": request, "item": "that one",
        "count": "a", "unit": "pack", "reference": "catalog_item",
    }]
    CATALOG_ADD.cart_check = CATALOG_ADD.actions

    reply = await chat(request)

    assert "Full total: ₹125" in reply and CATALOG_ADD.button is None
    assert CATALOG_ADD.inputs[-1]["catalog_item"] == "catalog_item"
    assert CATALOG_ADD.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 2}],
    }]


CORRECTED = DefaultShopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CORRECTED)], indirect=True)
async def test_explicit_same_pack_correction_applies_only_the_final_quantity(local_app):
    chat = await connect(local_app[0], CORRECTED)
    await chat("Use my home today")
    CORRECTED.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    request = "Add two more packs of milk. Actually, set the milk to four packs altogether."
    CORRECTED.actions = [action("cart_set", request, item="milk", count="four", unit="packs")]
    CORRECTED.cart_check = CORRECTED.actions

    reply = await chat(request)

    assert "Full total: ₹245" in reply and CORRECTED.button is None
    assert CORRECTED.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 4}],
    }]


class RaisedCatalog(DefaultShopper):
    def get_cart(self, request):
        response = super().get_cart(request)
        tool = json.loads(request.content).get("params", {}).get("name")
        if tool != "get_cart" or not response.is_success:
            return response
        data = response.json()
        cart = data["result"]["structuredContent"]
        milk_quantity = sum(item["quantity"] for item in cart["items"] if item["skuId"] == "milk-1")
        subtotal = int(cart["cartTotalAmount"]) + milk_quantity * (self.existing_milk_price - 60)
        cart["cartTotalAmount"] = str(subtotal)
        cart["billBreakdown"]["lineItems"][0]["value"] = str(subtotal)
        cart["billBreakdown"]["toPay"]["value"] = str(subtotal + self.fee)
        return httpx.Response(200, json=data)


RAISED_CATALOG = RaisedCatalog()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, RAISED_CATALOG)], indirect=True)
async def test_catalog_add_price_increase_holds_the_shown_pack_until_tap(local_app):
    shopper = RAISED_CATALOG
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    shopper.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    shopper.existing_milk_price = 61
    request = "Add one pack of that one"
    shopper.actions = [{
        "kind": "cart_add", "source": request, "item": "that one",
        "count": "one", "unit": "pack", "reference": "catalog_item",
    }]
    shopper.cart_check = shopper.actions

    offer = await chat(request)
    tap = shopper.button

    assert "Price rose from ₹60 to ₹61 per pack." in offer
    assert tap is not None and not shopper.writes
    assert "Full total: ₹127" in await chat("", tap)
    assert shopper.writes == [{
        "selectedAddressId": "home-id",
        "items": [{"spinId": "spin-milk-1", "skuId": "milk-1", "quantity": 2}],
    }]


class UnbrandedMilk(DefaultShopper):
    def search_products(self, args):
        data = super().search_products(args).json()
        for product in data["result"]["structuredContent"]["data"]["products"]:
            product["brand"] = None
        return httpx.Response(200, json=data)


CONFLICTING_PACKS = UnbrandedMilk()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, CONFLICTING_PACKS)], indirect=True)
async def test_named_add_never_prefers_a_different_seen_pack_over_cart_pack(local_app):
    shopper = CONFLICTING_PACKS
    chat = await connect(local_app[0], shopper)
    await chat("Use my home today")
    query = "Look up milk 500 ml"
    shopper.actions = [action("search", query, item="milk 500 ml")]
    assert "Milk (500 ml)" in await chat(query)
    request = "Add one more pack of milk"
    shopper.actions = [action("cart_add", request, item="milk", count="one", unit="pack")]
    shopper.cart_check = shopper.actions

    reply = await chat(request)

    assert "Which exact packs" in reply and not shopper.button and not shopper.writes


class CatalogPackVanished(DefaultShopper):
    vanished = False

    def search_products(self, args):
        data = super().search_products(args).json()
        if self.vanished:
            products = data["result"]["structuredContent"]["data"]["products"]
            products[:] = products[1:]
        return httpx.Response(200, json=data)


VANISHED = CatalogPackVanished()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, VANISHED)], indirect=True)
async def test_catalog_reference_never_substitutes_when_exact_pack_disappears(local_app):
    chat = await connect(local_app[0], VANISHED)
    await chat("Use my home today")
    VANISHED.actions = [action("search", "Look up milk", item="milk")]
    assert "₹60" in await chat("Look up milk")
    VANISHED.vanished = True
    request = "Add one pack of that one"
    VANISHED.actions = [{
        "kind": "cart_add", "source": request, "item": "that one",
        "count": "one", "unit": "pack", "reference": "catalog_item",
    }]
    VANISHED.cart_check = VANISHED.actions

    reply = await chat(request)

    assert "available pack" in reply and not VANISHED.button and not VANISHED.writes
