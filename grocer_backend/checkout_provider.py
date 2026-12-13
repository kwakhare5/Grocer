"""Typed Swiggy Instamart checkout and payment tool boundary."""

from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from grocer_backend.cart import CartCall, SwiggyCart
from grocer_backend.checkout_approval import CheckoutUnavailable
from grocer_backend.order_history import OrderDetails, SwiggyOrderHistory

Identifier = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]
Interval = Annotated[int, Field(gt=0, le=86_400_000)]
PLACED = frozenset({
    "placed", "order placed", "confirmed", "accepted", "processing", "packing", "packed",
    "ready for pickup", "picked up", "out for delivery", "on the way", "delivered", "completed",
})


def normalized(value: str) -> str:
    return " ".join(value.lower().replace("_", " ").replace("-", " ").split())


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class PaymentMethod(Strict):
    id: Identifier
    displayName: str | None = Field(default=None, min_length=1, max_length=120)
    kind: Literal["intent", "qr"] | None = None
    enabled: bool = True

    @property
    def label(self) -> str:
        if self.kind == "qr":
            return "UPI QR"
        return " ".join((self.displayName or "").split())


class PaymentOptions(Strict):
    placeOrderToolName: Literal["checkout"]
    allMethods: list[PaymentMethod] = Field(max_length=70)
    paymentAmount: str | None = Field(default=None, max_length=40)

    def upi_methods(self) -> list[PaymentMethod]:
        candidates = [method for method in self.allMethods if method.enabled and method.kind and method.label]
        if len({method.id for method in candidates}) != len(candidates):
            raise CheckoutUnavailable("Swiggy returned conflicting payment options.")
        return candidates


class PendingPayment(Strict):
    orderId: Identifier
    paasId: Identifier
    bridgeUrl: str = Field(min_length=1, max_length=1850)
    isQrFlow: bool
    pollingIntervalInMs: Interval
    maxTimeToPollForInMs: Interval
    paymentMethod: Literal["UPI"]
    status: Literal["PENDING_PAYMENT"]
    addressId: Identifier | None = None
    cartTotal: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)

    @property
    def payment_link(self) -> str | None:
        if not self.bridgeUrl.isascii() or any(not char.isprintable() or char.isspace() for char in self.bridgeUrl):
            return None
        try:
            url = urlsplit(self.bridgeUrl)
            host = url.hostname or ""
            trusted = host == "swiggy.com" or host.endswith(".swiggy.com")
            if (
                url.scheme == "https" and trusted and url.path.startswith("/")
                and url.username is None and url.password is None and url.port in (None, 443)
                and "\\" not in self.bridgeUrl
            ):
                return self.bridgeUrl
        except ValueError:
            return None
        return None


class StoreResult(Strict):
    orderId: Identifier | None = None
    status: str | None = Field(default=None, max_length=120)
    error: str | None = Field(default=None, max_length=1000)


class SplitCheckout(Strict):
    orders: list[StoreResult] = Field(min_length=1, max_length=40)
    orderCount: int
    successCount: int
    failureCount: int
    allSucceeded: bool
    paymentMethod: Literal["UPI"]
    addressId: Identifier | None = None
    cartTotal: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)


class PaymentStatus(Strict):
    paasId: Identifier
    orderId: Identifier | None = None
    addressId: Identifier | None = None
    status: str = Field(min_length=1, max_length=120)
    terminal: bool
    isTerminalSuccess: bool
    isTerminalFailure: bool
    cartTotal: float | None = Field(default=None, ge=0, le=1_000_000, allow_inf_nan=False)
    confirmed: bool | None = None
    orderStatus: str | None = Field(default=None, max_length=120)


class Confirmation(Strict):
    orderId: Identifier
    paasId: Identifier | None = None
    result: str = Field(min_length=1, max_length=120)
    orderStatus: str | None = Field(default=None, max_length=120)


class SwiggyCheckout:
    def __init__(self, call: CartCall) -> None:
        self._call = call
        self.cart = SwiggyCart(call)
        self.history = SwiggyOrderHistory(call)

    async def options(self) -> PaymentOptions:
        return PaymentOptions.model_validate(await self._call("get_payment_options", {}))

    async def start(self, address_id: str, app_id: str | None) -> PendingPayment | SplitCheckout:
        arguments: dict[str, JsonValue] = {"addressId": address_id, "paymentMethod": "UPI"}
        if app_id is None:
            arguments["generateUPIQR"] = True
        else:
            arguments["intentApp"] = app_id
        raw = await self._call("checkout", arguments)
        if isinstance(raw, dict) and "orders" in raw:
            return SplitCheckout.model_validate(raw)
        return PendingPayment.model_validate(raw)

    async def order_details(self, order_id: str) -> OrderDetails:
        details = OrderDetails.model_validate(await self._call("get_order_details", {"orderId": order_id}))
        if details.orderId != order_id:
            raise CheckoutUnavailable("Swiggy returned details for a different order.")
        return details

    async def status(self, order_id: str, payment_id: str) -> PaymentStatus:
        return PaymentStatus.model_validate(await self._call(
            "check_payment_status", {"orderId": order_id, "paasId": payment_id},
        ))

    async def confirm(self, order_id: str, payment_id: str) -> Confirmation:
        return Confirmation.model_validate(await self._call(
            "confirm_order", {"orderId": order_id, "paasId": payment_id},
        ))
