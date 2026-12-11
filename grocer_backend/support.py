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
_REPORT = re.compile(r"(?:(?:please|can you|help me) )?report (?:an? )?(?:issue|problem|error)(?: (.*))?")
_CANCELLATION = re.compile(r"\bcancel\b.{0,80}\border\b")
_UNSUPPORTED = (
    (re.compile(r"^(?:please )?refund\b|\b(?:get|request|need|want) (?:an? )?refund\b"), "refunds"),
    (re.compile(r"^(?:please )?return (?:my|this|an?)\s+(?:order|item|product)\b"), "returns"),
    (re.compile(r"^(?:please )?(?:apply|use|show|find) (?:an? )?(?:coupon|promo code)\b"), "coupons"),
    (re.compile(r"^(?:please )?(?:pay (?:with|by) cash|cash on delivery|cod)$"), "cash on delivery"),
)
_HELP = (
    "For help with an Instamart order, open the order in the Swiggy app and choose Help. "
    "To prepare a report about a problem in Grocer, reply 'report issue'."
)


def report_preview(issue: Issue) -> str:
    """Draft a report using only an approved, non-identifying issue description."""
    return (
        f"Draft for Swiggy support\n\n{_ISSUE_TEXT[issue]}\n\n"
        "Copy this into Help in the Swiggy app if you'd like to send it. "
        "You can edit it there before sending."
    )


def support_reply(body: str) -> str | None:
    """Handle explicit support requests before interpreting conversational shopping text."""
    command = " ".join(body.casefold().split()).rstrip("?.!")
    if command in {"help", "support", "customer care", "contact support"}:
        return _HELP
    report = _REPORT.fullmatch(command)
    if report:
        topic = report.group(1)
        for issue in Issue:
            if topic == issue.value:
                return report_preview(issue)
        examples = ", ".join(issue.value for issue in Issue)
        return f"Choose a topic for your report: {examples}. For example, reply 'report issue cart'."
    if _CANCELLATION.search(command):
        return "To cancel your Instamart order, please call Swiggy customer care at 080-67466729."
    for pattern, action in _UNSUPPORTED:
        if pattern.search(command):
            return f"Grocer doesn't handle {action}. Open Swiggy for available options."
    return None
