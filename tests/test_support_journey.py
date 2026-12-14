"""Support through the signed WhatsApp journey."""

import pytest
import test_connect_handoff
from test_connect_handoff import exchange
from test_prose import Shopper, connect

local_app = test_connect_handoff.local_app
SUPPORT_SHOPPER = Shopper()


@pytest.mark.asyncio
@pytest.mark.parametrize("local_app", [(exchange, SUPPORT_SHOPPER)], indirect=True)
async def test_help_invites_a_description_and_drafts_for_the_shopper(local_app):
    chat = await connect(local_app[0], SUPPORT_SHOPPER)
    help_text = await chat("I need help with my order")
    assert "describe what went wrong" in help_text
    draft = await chat("Could you draft a report about my payment failing?")
    assert "Draft for Swiggy support" in draft
    assert "couldn't confirm the payment status" in draft
    assert "Copy this into Help" in draft
    private_text = "report issue cartID=synthetic-private-id token=synthetic-private-token"
    withheld = await chat(private_text)
    assert "Choose a topic" in withheld
    assert "synthetic-private" not in withheld
    assert not SUPPORT_SHOPPER.intent_calls
    assert not SUPPORT_SHOPPER.calls
    assert not SUPPORT_SHOPPER.writes
