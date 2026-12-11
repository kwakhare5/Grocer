from grocer_backend.support import support_reply


def test_report_is_a_shopper_controlled_preview():
    preview = support_reply("Report issue cart")
    assert preview == (
        "Draft for Swiggy support\n\n"
        "I couldn't confirm the current cart or a cart change in Grocer.\n\n"
        "Copy this into Help in the Swiggy app if you'd like to send it. "
        "You can edit it there before sending."
    )


def test_report_does_not_echo_unstructured_sensitive_notes():
    reply = support_reply("report issue cartID=private-identifier token=secret")
    assert reply is not None and "Choose a topic" in reply
    assert "private-identifier" not in reply and "secret" not in reply


def test_unsupported_order_action_offers_an_available_channel():
    assert support_reply("Can you cancel my order?") == (
        "To cancel your Instamart order, please call Swiggy customer care at 080-67466729."
    )
    assert "doesn't handle refunds" in (support_reply("I want a refund") or "")


def test_support_handler_does_not_intercept_shopping_commands():
    assert support_reply("find milk") is None
    assert support_reply("cancel address") is None
    assert support_reply("cart") is None
