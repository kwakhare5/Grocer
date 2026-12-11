"""Instamart's live cart and bill boundary."""

import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    field_validator,
)

from grocer_backend.products import rupees

CartCall = Callable[[str, dict[str, JsonValue]], Awaitable[JsonValue]]
AMOUNT = re.compile(r"(-)?\s*(?:₹\s*)?(-)?\s*((?:[0-9]{1,12}|[0-9]{1,3}(?:,[0-9]{2,3})+)(?:\.[0-9]{1,2})?)")


def _paise(value: str | None) -> int | None:
    if value is None:
        return None
    if value.strip().casefold() == "free":
        return 0
    parsed = AMOUNT.fullmatch(value.strip())
    if parsed is None or (parsed[1] and parsed[2]):
        return None
    amount = int(Decimal(parsed[3].replace(",", "")) * 100)
    return -amount if parsed[1] or parsed[2] else amount


def _price(paise: int) -> str:
    return f"-{rupees(-paise)}" if paise < 0 else rupees(paise)


def _text(value: str) -> str:
    return " ".join(value.split())


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, populate_by_name=True)


class CartQuantity(_Strict):
    spin_id: str = Field(alias="spinId", min_length=1, max_length=256)
    sku_id: str = Field(alias="skuId", min_length=1, max_length=256)
    quantity: int = Field(gt=0)

    @property
    def identity(self) -> tuple[str, str]:
        return self.spin_id, self.sku_id


class CartItem(CartQuantity):
    name: str = Field(alias="itemName", min_length=1, max_length=240)
    variant: str | None = Field(alias="itemVariant", default=None, max_length=120)
    store_id: str | None = Field(alias="storeId", default=None, max_length=256)
    available: bool | None = Field(alias="isInStockAndAvailable", default=None)

    @field_validator("store_id", mode="before")
    @classmethod
    def normalize_store_id(cls, value: object) -> object:
        # Live Swiggy carts can use an integer for a store identifier.
        return str(value) if type(value) is int else value

    @property
    def label(self) -> str:
        name = _text(self.name)
        variant = _text(self.variant or "")
        return f"{name} ({variant})" if variant else name

    @property
    def state(self) -> tuple[str, str, str, int]:
        return self.store_id or "", self.spin_id, self.sku_id, self.quantity


class _CartAddress(_Strict):
    id: str = Field(min_length=1, max_length=256)
    category: str | None = Field(default=None, max_length=120)
    address_tag: str | None = Field(alias="addressTag", default=None, max_length=120)


class _BillLine(_Strict):
    label: str = Field(min_length=1, max_length=120)
    value: str = Field(min_length=1, max_length=40)


class _Bill(_Strict):
    line_items: list[_BillLine] = Field(alias="lineItems")
    to_pay: _BillLine | None = Field(alias="toPay", default=None)


class CartSnapshot(_Strict):
    items: list[CartItem]
    unserviceable: list[CartItem] = Field(alias="unserviceableItems", default_factory=list)
    selected_address_id: str | None = Field(alias="selectedAddress", default=None, min_length=1, max_length=256)
    address_details: _CartAddress | None = Field(alias="selectedAddressDetails", default=None)
    address_warning: str | None = Field(alias="addressWarning", default=None)
    cart_absent: bool = Field(alias="cartAbsent", default=False)
    cart_warning: dict[str, JsonValue] | None = Field(alias="cartWarning", default=None)
    cart_total: str | None = Field(alias="cartTotalAmount", default=None, max_length=40)
    raw_bill: JsonValue = Field(alias="billBreakdown", default=None)

    @property
    def address_id(self) -> str | None:
        return self.address_details.id if self.address_details else self.selected_address_id

    @property
    def fingerprint(self) -> str:
        state = [
            self.address_id, self.cart_absent, [item.state for item in self.items],
            sorted(item.state for item in self.unserviceable),
        ]
        return hashlib.sha256(json.dumps(state, separators=(",", ":")).encode()).hexdigest()

    @property
    def quantities(self) -> list[CartQuantity]:
        return [
            CartQuantity(spin_id=item.spin_id, sku_id=item.sku_id, quantity=item.quantity)
            for item in self.items
        ]

    @property
    def safe_to_replace(self) -> bool:
        address_conflict = (
            self.address_details is not None
            and self.selected_address_id is not None
            and self.address_details.id != self.selected_address_id
        )
        return (
            not address_conflict
            and not self.cart_warning
            and not self.address_warning
            and not self.unserviceable
            and all(item.available is not False for item in self.items)
            and not (self.cart_absent and self.items)
            and len({item.identity for item in self.items}) == len(self.items)
        )

    def _bill_lines(self, *, complete: bool) -> list[str]:
        incomplete = "Swiggy hasn’t provided a complete bill for this cart yet."
        try:
            bill = _Bill.model_validate(self.raw_bill)
        except ValidationError:
            return [incomplete]
        total = _paise(bill.to_pay.value) if bill.to_pay else None
        charges: list[tuple[str, int]] = []
        for line in bill.line_items:
            label, amount = _text(line.label), _paise(line.value)
            if not label or amount is None:
                complete = False
            else:
                charges.append((label, amount))
        lines = [f"{label}: {_price(amount)}" for label, amount in charges]
        if complete and total is not None and total >= 0 and charges and sum(v for _, v in charges) == total:
            lines.append(f"Full total: {_price(total)}")
        elif total is not None and total >= 0 and charges and sum(v for _, v in charges) != total:
            lines.append(f"Swiggy shows {_price(total)} payable, but the listed charges do not add up to that amount.")
        else:
            lines.append(incomplete)
        return lines

    def bill_reply(self, address_label: str | None = None) -> str:
        visible_items = self.items + self.unserviceable
        if not visible_items:
            return "Your Swiggy cart is empty."

        details = self.address_details
        address = address_label or ((details.address_tag or details.category) if details else None)
        header = f"Swiggy cart • {_text(address)}" if address and self.address_id else "Swiggy cart"
        lines = [header]
        stores = list(dict.fromkeys(item.store_id for item in visible_items))
        for index, store in enumerate(stores, 1):
            if len(stores) > 1:
                lines.append(f"Store {index}" if store is not None else "Store unavailable")
            for position, item in enumerate(visible_items, 1):
                if item.store_id == store:
                    unavailable = item in self.unserviceable or item.available is False
                    suffix = " (unavailable)" if unavailable else ""
                    lines.append(f"{position}. {item.label} × {item.quantity}{suffix}")

        lines.extend(self._bill_lines(complete=bool(address and self.address_id and self.safe_to_replace)))
        return "\n".join(lines)


class _CappedQuantity(_Strict):
    name: str = Field(alias="itemName", min_length=1, max_length=240)
    requested: int = Field(alias="requestedQuantity", gt=0)
    capped: int = Field(alias="cappedQuantity", ge=0)


class _UpdateResult(CartSnapshot):
    removed: list[CartItem] = Field(alias="removedOutOfStockItems", default_factory=list)
    reduced: list[_CappedQuantity] = Field(alias="reducedQuantityItems", default_factory=list)

    def notes(self) -> tuple[str, ...]:
        return (
            *(f"{item.label} went out of stock." for item in self.removed),
            *(f"Swiggy reduced {_text(item.name)} from {item.requested} to {item.capped}."
              for item in self.reduced),
        )


@dataclass(frozen=True)
class CartWriteReceipt:
    acknowledged: CartSnapshot
    adjustments: tuple[str, ...] = ()


class _ClearResult(_Strict):
    verified: Literal[True] | None
    acknowledged: Literal[True] | None = None


class CartWriteUnconfirmed(Exception):
    """The provider may have changed the cart. Read before any later write."""


class SwiggyCart:
    def __init__(self, call: CartCall) -> None:
        self._call = call

    async def read(self) -> CartSnapshot:
        return CartSnapshot.model_validate(await self._call("get_cart", {}))

    async def replace(self, address_id: str, items: list[CartQuantity]) -> CartWriteReceipt:
        """Send one replacement and validate its acknowledgement independently of a readback."""
        if not address_id or len({item.identity for item in items}) != len(items):
            raise ValueError("A replacement needs a saved address and distinct pack identities")
        if items:
            payload: list[JsonValue] = [
                {"spinId": item.spin_id, "skuId": item.sku_id, "quantity": item.quantity}
                for item in items
            ]
            accepted = _UpdateResult.model_validate(
                await self._call("update_cart", {"selectedAddressId": address_id, "items": payload})
            )
            if accepted.address_id != address_id:
                raise CartWriteUnconfirmed
            return CartWriteReceipt(accepted, accepted.notes())
        else:
            confirmation = _ClearResult.model_validate(await self._call("clear_cart", {}))
            if confirmation.verified is not True and confirmation.acknowledged is not True:
                raise CartWriteUnconfirmed
        return CartWriteReceipt(CartSnapshot(items=[]))
