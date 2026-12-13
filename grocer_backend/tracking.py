"""Provider-bound Instamart delivery status and ETA."""

import re
from math import ceil
from typing import Annotated

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from grocer_backend.order_history import (
    Identifier,
    OrderCall,
    OrderReadReply,
    OrderText,
    SwiggyOrderHistory,
    format_order_history,
    order_status,
)

EpochMilliseconds = Annotated[int, Field(gt=0, le=10_000_000_000_000)]
_ETA_TEXT = re.compile(
    r"(?:in )?\d{1,3}(?:\s*[-–]\s*\d{1,3})?\s*(?:mins?|minutes?|hrs?|hours?)|"
    r"(?:by )?(?:1[0-2]|0?[1-9]):[0-5][0-9]\s*[ap]m",
    re.IGNORECASE,
)
_NO_ETA = "Live ETA unavailable. Open Swiggy for delivery details."
_TERMINAL = {"Cancelled", "Delivered", "Completed", "Failed"}


class TrackingUnavailable(Exception):
    """The delivery response could not be verified for the selected order."""


class DeliveryStatus(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)

    orderId: Identifier
    deliveryBy: EpochMilliseconds | None
    serverNow: EpochMilliseconds
    etaText: OrderText | None = None
    cancelled: bool = False
    delivered: bool = False
    statusText: OrderText | None = None
    pollIntervalSec: Annotated[int, Field(gt=0, le=86_400)]

    @property
    def status(self) -> str:
        if self.cancelled:
            return "Cancelled"
        if self.delivered:
            return "Delivered"
        return order_status(self.statusText or "")

    @property
    def terminal(self) -> bool:
        return self.status in _TERMINAL

    @property
    def eta(self) -> str | None:
        if self.terminal:
            return None
        if self.etaText and _ETA_TEXT.fullmatch(self.etaText.strip()):
            return self.etaText.strip()
        if self.deliveryBy is not None:
            minutes = ceil((self.deliveryBy - self.serverNow) / 60_000)
            if 1 <= minutes <= 24 * 60:
                return "1 minute" if minutes == 1 else f"{minutes} minutes"
        return None


async def get_delivery_status(call: OrderCall, order_id: str, address_id: str) -> DeliveryStatus:
    status = DeliveryStatus.model_validate(
        await call("get_delivery_status", {"orderId": order_id, "addressId": address_id}),
    )
    text_status = order_status(status.statusText or "")
    if (status.orderId != order_id or (status.cancelled and status.delivered)
            or (status.cancelled and text_status in {"Delivered", "Completed"})
            or (status.delivered and text_status in {"Cancelled", "Failed"})):
        raise TrackingUnavailable
    return status


class SwiggyTracking:
    def __init__(self, call: OrderCall, *, unavailable: tuple[type[Exception], ...] = ()) -> None:
        self._call = call
        self._unavailable = (httpx.HTTPError, ValidationError, TrackingUnavailable, *unavailable)

    async def reply(
        self, reference: str | None = None, *, displayed_order_ids: tuple[str, ...] = (),
    ) -> OrderReadReply:
        history = SwiggyOrderHistory(self._call)
        if reference:
            order = await history.select(reference, displayed_order_ids=displayed_order_ids)
            if isinstance(order, OrderReadReply):
                return order
        else:
            active = await history.list_orders(active_only=True)
            if not active.orders:
                return OrderReadReply("Swiggy shows no active Instamart orders.")
            if len(active.orders) > 1 or active.hasMore:
                return OrderReadReply(
                    format_order_history(active) + "\nWhich delivery should I check?",
                    tuple(item.orderId for item in active.orders[:5]),
                )
            order = active.orders[0]

        status = order_status(order.currentStatus or order.status)
        eta = None
        if order.isActive and order.deliveryAddress is not None and status not in _TERMINAL:
            try:
                live = await get_delivery_status(self._call, order.orderId, order.deliveryAddress.id)
            except self._unavailable:
                pass  # The verified history status remains available.
            else:
                if live.status != "Status unavailable":
                    status = live.status
                eta = live.eta

        if status in _TERMINAL:
            text = f"Swiggy Instamart order · {status}"
        else:
            estimate = f"Swiggy’s latest delivery estimate · {eta}" if eta else _NO_ETA
            text = f"Swiggy Instamart order · {status}\n{estimate}"
        return OrderReadReply(text, (order.orderId,))
