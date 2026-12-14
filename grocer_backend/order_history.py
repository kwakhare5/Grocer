"""Read-only Instamart history and order details."""

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from grocer_backend.products import rupees

OrderCall = Callable[[str, dict[str, JsonValue]], Awaitable[JsonValue]]
Identifier = Annotated[str, Field(min_length=1, max_length=256)]
OrderText = Annotated[str, Field(min_length=1, max_length=240)]
Quantity = Annotated[int, Field(gt=0, le=10_000)]
Money = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]

_STATUS_TEXT = {
    "placed": "Placed",
    "order placed": "Placed",
    "confirmed": "Confirmed",
    "accepted": "Accepted",
    "processing": "Processing",
    "packing": "Packing",
    "packed": "Packed",
    "ready for pickup": "Ready for pickup",
    "picked up": "Picked up",
    "out for delivery": "Out for delivery",
    "on the way": "On the way",
    "delivered": "Delivered",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "canceled": "Cancelled",
    "failed": "Failed",
    "payment pending": "Payment pending",
}


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class OrderItem(_Strict):
    name: OrderText
    quantity: Quantity
    itemId: Identifier | None = None
    spinId: Identifier | None = None
    skuId: Identifier | None = None


class OrderAddress(_Strict):
    """Keep the reference only. The provider may also return contact details."""

    id: Identifier


class OrderSummary(_Strict):
    orderId: Identifier
    status: OrderText
    createdAt: OrderText
    updatedAt: OrderText | None = None
    orderType: OrderText
    currentStatus: OrderText | None = None
    historyStatus: OrderText | None = None
    isActive: bool
    totalAmount: Money
    items: list[OrderItem]
    paymentMethod: OrderText | None = None
    paymentStatus: OrderText | None = None
    storeName: OrderText | None = None
    deliveryAddress: OrderAddress | None = None


class OrderHistory(_Strict):
    orders: list[OrderSummary]
    hasMore: bool


class OrderDetailItem(_Strict):
    name: OrderText
    quantity: Quantity
    finalPrice: Money
    removed: bool


class OrderBillLine(_Strict):
    name: OrderText
    amount: OrderText


class OrderBill(_Strict):
    lineItems: list[OrderBillLine]
    grandTotal: OrderText


class OrderDetails(_Strict):
    orderId: Identifier
    status: OrderText
    totalBill: Money
    hasRefunds: bool
    items: list[OrderDetailItem]
    bill: OrderBill


class OrderHistoryUnavailable(Exception):
    """The provider reply cannot safely be used as Instamart history."""


@dataclass(frozen=True)
class OrderReadReply:
    text: str
    displayed_order_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class OrderReadRequest:
    kind: Literal["history", "tracking"]
    reference: str | None = None


_LIST = re.compile(
    r"(?:(?:show|list|check|see|view)(?: me)? |(?:can|could) (?:you show me|i see) )?"
    r"(?:(?:my )?(?:recent |past |previous )?orders|(?:my |the )?order history|"
    r"what (?:have i ordered|did i order before))"
)
_LATEST = re.compile(
    r"(?:my |the )?(?:last|latest|most recent) (?:instamart )?order|"
    r"what did i order last time"
)
_POSITION = re.compile(
    r"(?:the )?(first|second|third|fourth|fifth|[1-5](?:st|nd|rd|th)?)(?: one| order)?|"
    r"(?:the )?order (first|second|third|fourth|fifth|[1-5])"
)
_ORDINALS = dict(zip(("first", "second", "third", "fourth", "fifth"), range(1, 6), strict=True))
_PRONOUNS = {"it", "that", "that one", "that order", "this order"}
_TRACKING = re.compile(
    r"(?:can you )?track(?: the delivery for)? (.+)|"
    r"(?:where is|where's|what's the status of|what is the status of|"
    r"when will|has|is) (.+?)(?: arrive| been delivered| on the way)?"
)
_DETAIL = re.compile(
    r"(?:show(?: me)? |can you show me |give me |check |open )"
    r"(?:(?:the )?(?:items|details|bill) (?:in|for|of) )?(.+)|"
    r"(?:what (?:was|is) in|what did i buy in|tell me about) (.+)"
)
_TRACK_DEFAULT = {"my order", "my delivery", "the delivery", "delivery", "order", "my active order"}
_ASK_ORDER = "Which order did you mean? I can show your recent Instamart orders."


def _order_phrase(reference: str | None) -> str:
    return " ".join((reference or "").casefold().replace("’", "'").split()).rstrip("?.!")


def _order_position(reference: str) -> int | None:
    position = _POSITION.fullmatch(reference)
    if position is None:
        return None
    value = position[1] or position[2]
    return int(value[0]) if value[0].isdigit() else _ORDINALS[value]


def order_read_request(
    body: str, *, has_displayed_orders: bool = False, displayed_kind: Literal["history", "tracking"] = "history",
) -> OrderReadRequest | None:
    """Recognize a whole, explicit order-read request before the public vocabulary gate."""
    phrase = _order_phrase(body).removeprefix("please ").removesuffix(" please")
    if _LIST.fullmatch(phrase):
        return OrderReadRequest("history")
    track = _TRACKING.fullmatch(phrase)
    if track:
        target = track[1] or track[2]
        if target in _TRACK_DEFAULT:
            return OrderReadRequest("tracking")
        if _LATEST.fullmatch(target) or (
            has_displayed_orders and (target in _PRONOUNS or _order_position(target) is not None)
        ):
            return OrderReadRequest("tracking", target)
    detail = _DETAIL.fullmatch(phrase)
    target = (detail[1] or detail[2]) if detail else phrase
    if _LATEST.fullmatch(target):
        return OrderReadRequest("history", target)
    if has_displayed_orders and (target in _PRONOUNS or _order_position(target) is not None):
        return OrderReadRequest(displayed_kind, target)
    return None


_OVERVIEW_OPEN = re.compile(r"^(?:(?:can|could|would) you |i (?:need|want|would like) to )?(?:please )?")
_SHOPPING_ACTION = re.compile(r"^(?:add|change|clear|find|remove|search|set)\b")
_SHOPPING_VIEW = re.compile(r"(?:show|list|check)(?: me)? (?:my |the )?(?:addresses|cart|basket|bill)")
_POSSIBLE_ORDER_TARGET = re.compile(
    r"\b(?:orders?|delivery|last|latest|recent|first|second|third|fourth|fifth|other|"
    r"that|this|it|ones?|those|only|except|instead)\b"
)


def _independent_overview_sibling(phrase: str) -> bool:
    # A trailing clause can safely stand apart when it clearly requests its own view or shopping action.
    order = order_read_request(phrase)
    return bool(
        (order and order.reference is None) or _SHOPPING_VIEW.fullmatch(phrase)
        or (_SHOPPING_ACTION.match(phrase) and not _POSSIBLE_ORDER_TARGET.search(phrase))
    )


def grounded_order_overview(
    body: str, kind: Literal["history", "tracking"],
) -> OrderReadRequest | None:
    """Verify a complete order overview and decline ambiguous trailing qualifiers."""
    clauses = [
        _OVERVIEW_OPEN.sub("", clause.strip(" ,").removesuffix(" please"), count=1)
        for clause in re.split(r"\b(?:and|also|plus)\b", _order_phrase(body))
    ]
    if re.match(r"^(?:if|unless|only)\b", clauses[0]):
        return None
    for index, phrase in enumerate(clauses):
        if not all(map(_independent_overview_sibling, clauses[index + 1:])):
            continue
        if kind == "tracking" and (question := re.fullmatch(r"(?:check )?where (.+) is", phrase)):
            phrase = "where is " + question[1]
        request = order_read_request(phrase)
        if request and request.kind == kind and request.reference is None:
            return request
    return None


class SwiggyOrderHistory:

    def __init__(self, call: OrderCall) -> None:
        self._call = call

    async def list_orders(self, *, count: int = 5, active_only: bool = False) -> OrderHistory:
        if type(count) is not int or not 1 <= count <= 20:
            raise ValueError("Order history count must be between 1 and 20")
        data = await self._call(
            "get_orders", {"orderType": "INSTAMART", "count": count, "activeOnly": active_only},
        )
        history = OrderHistory.model_validate(data)
        if any(
            order.orderType != "INSTAMART" or (active_only and not order.isActive)
            for order in history.orders
        ):
            raise OrderHistoryUnavailable("Unexpected order type or activity")
        if len({order.orderId for order in history.orders}) != len(history.orders):
            raise OrderHistoryUnavailable("Order history repeats an identifier")
        return history

    async def get_details(self, order: OrderSummary) -> OrderDetails:
        if order.orderType != "INSTAMART":
            raise OrderHistoryUnavailable("Unexpected order type")
        details = OrderDetails.model_validate(
            await self._call("get_order_details", {"orderId": order.orderId}),
        )
        if details.orderId != order.orderId:
            raise OrderHistoryUnavailable("The detail response did not match the selected order")
        return details

    async def reply(
        self, reference: str | None = None, *, displayed_order_ids: tuple[str, ...] = (),
    ) -> OrderReadReply:
        phrase = _order_phrase(reference)
        if not phrase or _LIST.fullmatch(phrase):
            history = await self.list_orders()
            return OrderReadReply(format_order_history(history), tuple(order.orderId for order in history.orders[:5]))
        order = await self.select(phrase, displayed_order_ids=displayed_order_ids)
        if isinstance(order, OrderReadReply):
            return order
        return OrderReadReply(format_order_details(await self.get_details(order)), (order.orderId,))

    async def select(
        self, reference: str, *, displayed_order_ids: tuple[str, ...],
    ) -> OrderSummary | OrderReadReply:
        phrase = _order_phrase(reference)
        if _LATEST.fullmatch(phrase):
            history = await self.list_orders(count=1)
            if history.orders:
                return history.orders[0]
            return OrderReadReply(format_order_history(history))
        position = _order_position(phrase)
        if position is None and phrase in _PRONOUNS and len(displayed_order_ids) == 1:
            position = 1
        if position is None or position > len(displayed_order_ids):
            return OrderReadReply(_ASK_ORDER, displayed_order_ids)
        selected = displayed_order_ids[position - 1]
        history = await self.list_orders(count=20)
        for order in history.orders:
            if order.orderId == selected:
                return order
        return OrderReadReply("I couldn’t verify that order in Swiggy. I can show your recent orders again.")


def order_status(raw: str) -> str:
    normalized = " ".join(raw.lower().replace("_", " ").split())
    return _STATUS_TEXT.get(normalized, "Status unavailable")


def _date(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return "Date unavailable"


def _money(value: float) -> str:
    paise = (Decimal(str(value)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return rupees(int(paise))


def _label(value: str, limit: int = 100) -> str:
    return " ".join(value.split())[:limit]


def format_order_history(history: OrderHistory, *, limit: int = 5) -> str:
    """Preserve provider ordering so positions map onto the displayed list."""
    if not 1 <= limit <= 10:
        raise ValueError("Visible order count must be between 1 and 10")
    if not history.orders:
        return "Swiggy returned no matching Instamart orders from the last 15 days."
    lines = ["Recent Swiggy Instamart orders"]
    for position, order in enumerate(history.orders[:limit], 1):
        status = order_status(order.currentStatus or order.status)
        total = _money(order.totalAmount)
        lines.append(f"{position}. {_date(order.createdAt)} · {status} · {total}")
    if history.hasMore or len(history.orders) > limit:
        lines.append("Swiggy has more recent orders than shown here.")
    return "\n".join(lines)


def format_order_details(details: OrderDetails) -> str:
    lines = [f"Swiggy Instamart order · {order_status(details.status)}"]
    for item in details.items[:8]:
        suffix = " (removed by Swiggy)" if item.removed else f" · {_money(item.finalPrice)}"
        lines.append(f"• {_label(item.name)} × {item.quantity}{suffix}")
    if len(details.items) > 8:
        lines.append(f"Plus {len(details.items) - 8} more item entries.")
    lines.append(f"Order total: {_money(details.totalBill)}")
    if details.hasRefunds:
        lines.append("Swiggy lists a refund for this order. Check Swiggy for the refund details.")
    return "\n".join(lines)
