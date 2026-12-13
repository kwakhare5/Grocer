"""Bind shopper references to products and cart rows already shown."""

from collections.abc import Sequence
from typing import TypeVar
from unicodedata import normalize

from grocer_backend.cart import CartItem
from grocer_backend.products import Pack

_ShownProduct = TypeVar("_ShownProduct", bound=Pack | CartItem)


def _normalized(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().split())


def _title(item: Pack | CartItem) -> str:
    if isinstance(item, Pack):
        return item.label.removesuffix(f" ({item.size})")
    return item.name


def bind_named_product(reference: str, shown: Sequence[_ShownProduct]) -> _ShownProduct | None:
    """Return the original row for a unique shown label or title.

    The caller must supply the rows from the relevant view and validate that
    view against current provider state before a write.
    """
    name = _normalized(reference)
    if not name:
        return None
    matches = [
        item for item in shown
        if name in (_normalized(item.label), _normalized(_title(item)))
    ]
    return matches[0] if len(matches) == 1 else None
