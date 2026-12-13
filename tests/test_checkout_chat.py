"""Exercise checkout only with synthetic HTTP responses and disposable PostgreSQL."""
import json
from pathlib import Path

import httpx
import pytest
import test_connect_handoff
from test_checkout_flow import Provider
from test_connect_handoff import exchange
from test_prose import CartButtons, connect

local_app = test_connect_handoff.local_app


class PaymentChat(CartButtons):
    checkout_simulation = True

    def __init__(self):
        super().__init__()
        self.provider = Provider()
        self.address_transport = httpx.MockTransport(self.handle_payment)

    async def handle_payment(self, request):
        params = json.loads(request.content)["params"]
        if params["name"] == "get_addresses":
            data = {"addresses": [{"id": "delivery-address", "addressLine": "Test delivery line",
                                   "addressTag": "Home"}], "pagination": {"total": 1, "hasMore": False}}
        else:
            data = await self.provider(params["name"], params["arguments"])
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": data}})


PAYMENT = PaymentChat()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, PAYMENT)], indirect=True)
async def test_checkout_requires_signed_button_then_blocks_edits(local_app):
    client, db = local_app
    await db.execute(Path("db/local-checkout.sql").read_text(encoding="utf-8"))
    chat = await connect(client, PAYMENT)
    assert "Google Pay" in await chat("Can I pay by UPI?")
    prompt = await chat("Google Pay")
    assert "Test delivery line" in prompt and "10 minutes" in prompt and "Milk" in prompt
    button = PAYMENT.button
    assert button.startswith("checkout:")
    await chat("yes")
    await chat(button)
    assert PAYMENT.provider.start_calls == 0
    assert "synthetic-payment" in await chat("", button)
    await chat("", button)
    assert "paused" in await chat("Remove the milk")
    assert "paused" in await chat("Please empty my cart")
    assert "synthetic-payment" in await chat("Checkout")
    await db.execute("UPDATE shopping_checkout_attempt SET state = 'unknown'")
    assert "couldn’t confirm" in await chat("Checkout")
    assert PAYMENT.provider.start_calls == 1
