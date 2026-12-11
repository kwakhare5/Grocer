"""Read-only Instamart history and order details."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated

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
    model_config = ConfigDict(strict=True)


class OrderItem(_Strict):
    name: OrderText
    quantity: Quantity
    itemId: Identifier | None = None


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


def _status(raw: str) -> str:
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
        status = _status(order.currentStatus or order.status)
        total = _money(order.totalAmount)
        lines.append(f"{position}. {_date(order.createdAt)} · {status} · {total}")
    if history.hasMore or len(history.orders) > limit:
        lines.append("Swiggy has more recent orders than shown here.")
    return "\n".join(lines)


def format_order_details(details: OrderDetails) -> str:
    lines = [f"Swiggy Instamart order · {_status(details.status)}"]
    for item in details.items[:8]:
        suffix = " (removed by Swiggy)" if item.removed else f" · {_money(item.finalPrice)}"
        lines.append(f"• {_label(item.name)} × {item.quantity}{suffix}")
    if len(details.items) > 8:
        lines.append(f"Plus {len(details.items) - 8} more item entries.")
    lines.append(f"Order total: {_money(details.totalBill)}")
    if details.hasRefunds:
        lines.append("Swiggy lists a refund for this order. Check Swiggy for the refund details.")
    return "\n".join(lines)
