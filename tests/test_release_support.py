import pytest

from grocer_backend.support import support_reply


@pytest.mark.parametrize(
    ("message", "description"),
    [
        ("Could you draft a report about my payment failing?", "couldn't confirm the payment status"),
        ("Help me report that my cart didn’t update", "couldn't confirm the current cart"),
        ("I need help cancelling my order", "080-67466729"),
        ("I want to cancel my milk order", "080-67466729"),
    ],
)
def test_natural_support_requests_produce_safe_previews_and_fallbacks(message, description):
    assert description in (support_reply(message) or "")


@pytest.mark.parametrize(
    "message",
    ["Find milk and help me report a cart issue", "Don't cancel my order", "Help me find milk"],
)
def test_support_does_not_consume_other_actions(message):
    assert support_reply(message) is None
