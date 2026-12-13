"""Describe a lower unit price using current Swiggy search results."""

import re
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from unicodedata import normalize

from grocer_backend.products import Pack, SearchPage, Variation, rupees, variants

_QUANTITY = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(kg|g|ml|l|count|ct|pcs?|pieces?)", re.ASCII)
_UNITS = {"kg": ("gram", 1000), "g": ("gram", 1), "l": ("millilitre", 1000), "ml": ("millilitre", 1)}
# Limits for one shopper pack, in grams, millilitres, or pieces.
_MAX_AMOUNTS = {"gram": 25_000, "millilitre": 25_000, "piece": 1_000}


def _product_label(pack: Pack) -> tuple[str, str]:
    return normalize("NFC", pack.name).casefold(), normalize("NFC", pack.brand).casefold()


def _unit_price(variation: Variation, pack: Pack) -> tuple[str, Fraction] | None:
    if (
        not pack.available
        or pack.price_paise <= 0
        or Decimal(str(variation.price.offerPrice)) * 100 != pack.price_paise
        or not pack.name
        or any(char.isnumeric() for char in normalize("NFKC", f"{pack.brand} {pack.name}"))
    ):
        return None

    quantity = _QUANTITY.fullmatch(pack.size.casefold())
    if quantity is None:
        return None
    count, unit = quantity.groups()
    base, multiplier = _UNITS.get(unit, ("piece", 1))
    amount = Fraction(count) * multiplier
    if not 1 <= amount <= _MAX_AMOUNTS[base] or (base == "piece" and amount.denominator != 1):
        return None
    return base, pack.price_paise / amount


def unit_price_tip(page: SearchPage, selected: Pack) -> str | None:
    """Compare a primary search result with available variants of the same item.

    The caller supplies a current search page for the shopper's active address.
    """
    identities = Counter(
        (variant.spinId, variant.skuId)
        for product in page.products + (page.similarProducts or [])
        for variant in product.variations
    )
    if identities[selected.identity] != 1:
        return None

    for product in page.products:
        group = list(zip(product.variations, variants([product]), strict=True))
        for variation, pack in group:
            if pack == selected:
                return _group_tip(group, variation, pack, identities)
    return None


def _group_tip(
    group: list[tuple[Variation, Pack]], variation: Variation, selected: Pack,
    identities: Counter[tuple[str, str]],
) -> str | None:
    current = _unit_price(variation, selected)
    if current is None:
        return None
    unit, best_price_per_unit = current
    best_pack: Pack | None = None
    selected_label = _product_label(selected)
    for offer, pack in group:
        if (
            pack.identity == selected.identity
            or identities[pack.identity] != 1
            or _product_label(pack) != selected_label
        ):
            continue
        price = _unit_price(offer, pack)
        if price is not None and price[0] == unit and price[1] < best_price_per_unit:
            best_pack = pack
            best_price_per_unit = price[1]
    if best_pack is None:
        return None
    return (
        f"{best_pack.label} costs {rupees(best_pack.price_paise)} and is cheaper per {unit} "
        f"than {selected.label} at {rupees(selected.price_paise)}."
    )
