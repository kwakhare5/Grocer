"""Shopper-controlled support replies and sanitized report previews."""

import re
from enum import StrEnum


class Issue(StrEnum):
    SIGN_IN = "sign-in"
    ADDRESS = "address"
    SEARCH = "search"
    CART = "cart"
    PAYMENT = "payment"
    ORDER = "order"


_ISSUE_TEXT = {
    Issue.SIGN_IN: "I couldn't connect my Swiggy account in Grocer.",
    Issue.ADDRESS: "I couldn't manage a saved delivery address in Grocer.",
    Issue.SEARCH: "I couldn't get product results for my delivery address in Grocer.",
    Issue.CART: "I couldn't confirm the current cart or a cart change in Grocer.",
    Issue.PAYMENT: "I couldn't confirm the payment status for my Instamart order in Grocer.",
    Issue.ORDER: "I couldn't confirm the status of my Instamart order in Grocer.",
}
_REPORT = re.compile(
    r"(?:(?:please|can you|could you|help me|i want to|i need to) )?"
    r"(?:report(?: (?:an? )?(?:issue|problem|error))?|(?:draft|prepare|write) (?:me )?a report)"
    r"(?: (?:that|about|for|with)\b)?(?: (.*))?"
)
_CANCELLATION = re.compile(
    r"(?:(?:(?:please|can you|could you|help me|how do i|i want to|i need to) )?cancel|"
    r"(?:(?:i need|can i get) )?help (?:with )?cancel(?:l)?ing)"
    r" (?:my |this |the |an? )?(?:(?!(?:and|or|then|if)\b)[\w-]+ ){0,4}order"
)
_ISSUE_WORDS = {
    Issue.SIGN_IN: re.compile(r"sign[- ]?in|login|log[- ]?in|connect"),
    Issue.ADDRESS: re.compile(r"address"),
    Issue.SEARCH: re.compile(r"search|results"),
    Issue.CART: re.compile(r"cart|basket"),
    Issue.PAYMENT: re.compile(r"payment|upi|charge"),
    Issue.ORDER: re.compile(r"order|delivery"),
}
_TOPIC_WORDS = re.compile(
    r"(?:my|the|is|failed|failing|didn't|won't|update|working|work|wrong|problem|issue|error|"
    r"not|updating|in|grocer|swiggy|with|can't|couldn't|a|an|finding|failed|was|having|"
    r"did|went|go|through|to|unavailable|stuck|pending|missing|late|still)"
)
_UNSUPPORTED = (
    (re.compile(r"^(?:please )?refund\b|\b(?:get|request|need|want) (?:an? )?refund\b"), "refunds"),
    (re.compile(r"^(?:please )?return (?:my|this|an?)\s+(?:order|item|product)\b"), "returns"),
    (re.compile(r"^(?:please )?(?:apply|use|show|find) (?:an? )?(?:coupon|promo code)\b"), "coupons"),
    (re.compile(r"^(?:please )?(?:pay (?:with|by) cash|cash on delivery|cod)$"), "cash on delivery"),
)
_HELP = (
    "For help with an Instamart order, open the order in the Swiggy app and choose Help. "
    "I can draft a note for Swiggy if you ask for one and describe what went wrong."
)


def report_preview(issue: Issue) -> str:
    """Draft a report using only an approved, non-identifying issue description."""
    return (
        f"Draft for Swiggy support\n\n{_ISSUE_TEXT[issue]}\n\n"
        "Copy this into Help in the Swiggy app if you'd like to send it. "
        "You can edit it there before sending."
    )


def _phrase(value: str) -> str:
    return " ".join(value.casefold().replace("’", "'").split()).rstrip("?.!")


def support_action_reply(reference: str | None) -> str:
    """Use only approved topic text from a typed support interpretation."""
    topic = _phrase(reference or "")
    if not topic or topic in {"help", "support", "contact support", "customer care"}:
        return _HELP
    explicit = next((issue for issue in Issue if topic == issue.value), None)
    if explicit is not None:
        return report_preview(explicit)
    reported = {
        issue
        for issue, pattern in _ISSUE_WORDS.items()
        if pattern.search(" " + topic + " ")
        and all(
            _TOPIC_WORDS.fullmatch(word) or pattern.fullmatch(word)
            for word in topic.split()
        )
    }
    if len(reported) == 1:
        return report_preview(reported.pop())
    return "Choose a topic for your report. Was it about signing in, your address, search, cart, payment, or order?"


def support_reply(body: str) -> str | None:
    """Handle explicit support requests before interpreting conversational shopping text."""
    command = _phrase(body)
    if command in {"help", "support", "customer care", "contact support", "i need help with my order"}:
        return _HELP
    report = _REPORT.fullmatch(command)
    if report:
        return support_action_reply(report.group(1) or "report")
    if _CANCELLATION.fullmatch(command):
        return "To cancel your Instamart order, please call Swiggy customer care at 080-67466729."
    for pattern, action in _UNSUPPORTED:
        if pattern.search(command):
            return f"Grocer doesn't handle {action}. Open Swiggy for available options."
    return None
