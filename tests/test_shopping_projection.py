"""Check the text allowed to leave Grocer using the installed local model."""

import pytest

from grocer_backend.shopping_projection import ShoppingIssue, project_shopping_text


@pytest.mark.parametrize(
    "message",
    [
        "Chuck two more oat milks in there, ditch the crackers, and only grab eggs if the free-range ones are available.",
        "Does my basket have three packs?",
        "Can you find gochujang and broken rice?",
        "Find some Amul chocolate ice cream.",
        "Check if oat milk is in stock.",
        "I need eggs by tuesday.",
        "Can you look for oat milk?",
        "What types of kombucha have you got?",
        "Do you stock anything on offer?",
        "Chuck in two more packs of muesli and make the crackers five packs.",
        "What am I paying for everything in the basket, fees and all?",
        "Pop in one more pack of noodles only if the tofu's in stock.",
        "Have you got pearl barley? Could you also tell me what I’m paying in total?",
        "Toss in 2 packs of kefir—hang on, I want 3 packs of kefir altogether.",
    ],
)
def test_ordinary_shopping_keeps_the_exact_original_text(message: str) -> None:
    assert project_shopping_text(message) == message


@pytest.mark.parametrize(
    "message",
    [
        "I'm right by White Farm. Do you have milk?",
        "Do you carry oat milk in White Farm?",
        "Do you carry oat milk in white farm?",
        "I'm parked by juniper court. Got any halloumi?",
        "Do you sell skyr near Tallow Works?",
        "Have you got pearl barley? I’m paying at willow court.",
        "Have you got pearl barley? I’m staying in total.",
        "Could you get muffins for Jamie in the basket order?",
        "Toss in 2 packs of kefir for jamie.",
        "Toss in 2 packs of kefir near white farm.",
        "Toss in 2 packs of Alice’s kefir.",
        "Toss in 2 packs of Jamie—hang on, I want 3 packs of Jamie altogether.",
        "I'm next to Pack Test Tower. Could you grab bread?",
        "Could you look up bread? Ring me on +91 60000 00002.",
        "Any labneh? My flat is opposite Indigo Works.",
        "I'm next to blue towers, grab milk.",
        "I live in bangalore. Could you show my cart?",
        "get 2 onions and milk for jane doe",
        "For Alice, grab milk.",
        "For alice, grab milk.",
        "Will you check the cart for Carol?",
        "Chuck wants milk.",
        "My name is Jane Doe. Please look up bread.",
        "My name is Sample Shopper",
        "My building is brooklands. Can you find bread?",
        "My flat is bluebell, show the cart",
        "Flat 2B, Sample Street",
        "My card number is 12345678",
        "My order number is 12",
        "Email test@example.invalid about my cart",
        "Milk for the address I just gave you",
        "Call me on +91 98765 43210",
    ],
)
def test_private_shopping_text_stays_local(message: str) -> None:
    assert project_shopping_text(message) is ShoppingIssue.PRIVATE


@pytest.mark.parametrize(("message", "issue"), [
    ("आधे किलो चावल खरीदो", ShoppingIssue.UNCLEAR),
    ("Find bread " * 23, ShoppingIssue.TOO_LONG),
])
def test_projection_distinguishes_unsupported_and_overlong_text(message: str, issue: ShoppingIssue) -> None:
    assert project_shopping_text(message) is issue


def test_conditional_modifier_requests_more_evidence_than_a_complement() -> None:
    from grocer_backend.shopping_projection import has_unresolved_clause_scope

    assert has_unresolved_clause_scope("Find oat milk only if eggs are available.")
    assert not has_unresolved_clause_scope("Can you tell me if oat milk is available?")
