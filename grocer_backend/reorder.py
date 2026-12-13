"""Build an exact-match reorder preview without calling Swiggy or changing the cart."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from grocer_backend.cart import CartQuantity, CartSnapshot
from grocer_backend.products import Pack, rupees

PackID = Annotated[str, Field(min_length=1, max_length=256)]
PackIdentity = tuple[str, str]


class ReorderUnavailable(Exception):
    """Cart state does not support a safe reorder."""


class ReorderRequest(BaseModel):
    """A previous order line with a provider-verified pack identity when available."""

    model_config = ConfigDict(strict=True, frozen=True)

    label: str = Field(min_length=1, max_length=240)
    quantity: int = Field(gt=0, le=10_000)
    identity: tuple[PackID, PackID] | None = None


@dataclass(frozen=True, slots=True)
class ReorderLine:
    identity: PackIdentity = field(repr=False)
    label: str
    quantity: int
    price_paise: int


@dataclass(frozen=True, slots=True)
class SkippedReorderLine:
    label: str
    quantity: int
    reason: str


@dataclass(frozen=True, slots=True)
class ReorderPreview:
    address_id: str = field(repr=False)
    cart_fingerprint: str = field(repr=False)
    available: tuple[ReorderLine, ...]
    skipped: tuple[SkippedReorderLine, ...]
    _cart_quantities: tuple[tuple[str, str, int], ...] = field(repr=False)

    def reply(self) -> str:
        lines = ["Reorder preview"]
        if self.available:
            lines.append("These quantities would be added to your current cart:")
            lines.extend(
                f"• {line.label} × {line.quantity} at {rupees(line.price_paise)} each"
                for line in self.available
            )
        else:
            lines.append("No items can be added from this list.")
        if self.skipped:
            lines.append("Skipped:")
            lines.extend(f"• {line.label} × {line.quantity} — {line.reason}" for line in self.skipped)
        return "\n".join(lines)

    def quantities_after_acceptance(self, fresh_preview: "ReorderPreview") -> list[CartQuantity]:
        """Compare the accepted preview with a new cart and offer read before merging."""
        if self != fresh_preview:
            raise ReorderUnavailable("The cart or reorder offers changed. Show the new preview.")
        if not self.available:
            raise ReorderUnavailable("There are no items to add.")

        quantities = {(spin_id, sku_id): qty for spin_id, sku_id, qty in self._cart_quantities}
        for line in self.available:
            quantities[line.identity] = quantities.get(line.identity, 0) + line.quantity
        return [
            CartQuantity(spin_id=spin_id, sku_id=sku_id, quantity=qty)
            for (spin_id, sku_id), qty in quantities.items()
        ]


def _label(value: str) -> str:
    return " ".join(value.split())[:120].strip() or "Item"


def plan_reorder(
    requested: Sequence[ReorderRequest],
    offers: Sequence[Pack],
    *,
    offer_address_id: str,
    cart: CartSnapshot,
) -> ReorderPreview:
    """Use current offers fetched for one address. Compare IDs, never display names."""
    if not offer_address_id or not cart.safe_to_replace:
        raise ReorderUnavailable("Check the current cart in Swiggy before reordering.")
    if cart.address_id != offer_address_id and (cart.address_id is not None or cart.items):
        raise ReorderUnavailable("The cart and current offers use different delivery addresses.")

    live: dict[PackIdentity, Pack] = {}
    conflicts: set[PackIdentity] = set()
    for offer in offers:
        existing = live.get(offer.identity)
        if existing is not None and existing != offer:
            conflicts.add(offer.identity)
        live[offer.identity] = offer

    additions: dict[PackIdentity, ReorderLine] = {}
    skipped: list[SkippedReorderLine] = []
    for item in requested:
        identity = item.identity
        if identity is None:
            reason = "Swiggy did not identify the exact pack"
        elif identity in conflicts:
            reason = "Swiggy returned conflicting details for the pack"
        elif (offer := live.get(identity)) is None:
            reason = "the exact pack did not appear in current results"
        elif not offer.available:
            reason = "the exact pack is unavailable at this address"
        elif offer.price_paise < 0:
            reason = "Swiggy did not give a valid current price"
        else:
            earlier = additions.get(identity)
            qty = item.quantity + (earlier.quantity if earlier is not None else 0)
            additions[identity] = ReorderLine(identity, _label(offer.label), qty, offer.price_paise)
            continue
        skipped.append(SkippedReorderLine(_label(item.label), item.quantity, reason))

    return ReorderPreview(
        address_id=offer_address_id,
        cart_fingerprint=cart.fingerprint,
        available=tuple(additions.values()),
        skipped=tuple(skipped),
        _cart_quantities=tuple((item.spin_id, item.sku_id, item.quantity) for item in cart.quantities),
    )
