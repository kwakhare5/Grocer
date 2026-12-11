"""Describe and compare Instamart packs without changing the shopper's cart."""

import re
from decimal import ROUND_HALF_UP, Decimal

from pydantic import BaseModel, ConfigDict, Field

SEARCH = re.compile(r"(?:find|search(?: for)?)(?:\s+(.{1,120}))?", re.IGNORECASE)
KEEP = re.compile(r"keep(?: ([1-3]))?", re.IGNORECASE)
PACK = re.compile(r"(?<!\w)(\d+(?:\.\d+)?)\s*(kg|g|ml|l|pcs?|pieces?)\b", re.IGNORECASE)
MAX_LIST_ITEMS = 8
GROCERY_PREFIX = re.compile(r"^(?:please\s+)?i\s+(?:want|need|would like)\b\s*", re.IGNORECASE)
GROCERY_NAME = re.compile(r"[a-z]+(?:[ -][a-z]+){0,4}", re.IGNORECASE)
GROCERY_ENDINGS = {
    "apple", "apples", "atta", "banana", "bananas", "bread", "butter", "cabbage", "carrot",
    "carrots", "cheese", "chicken", "coffee", "curd", "dal", "eggs", "flour", "ghee", "milk",
    "oil", "onion", "onions", "paneer", "potato", "potatoes", "rice", "salt", "sugar", "tea",
    "tomato", "tomatoes", "water", "yogurt",
}
NON_PRODUCT_WORDS = {
    "add", "and", "cancel", "change", "checkout", "delete", "for", "he", "her", "his",
    "i", "is", "me", "my", "need", "on", "order", "our", "pay", "remove", "she", "their",
    "them", "they", "to", "track", "want", "we", "where", "with", "you", "your",
}


def search_query(message: str) -> str | None:
    """Recognize a deliberate lookup or a short, recognizable grocery request."""
    explicit = SEARCH.fullmatch(message)
    if explicit is not None:
        return (explicit[1] or "").strip()
    candidate = " ".join(message.rstrip("!?. ").split())
    candidate = GROCERY_PREFIX.sub("", candidate, count=1)
    candidate = re.sub(r"\s+please$", "", candidate, flags=re.IGNORECASE)
    if len(candidate) > 120:
        return None
    name = " ".join(PACK.sub(" ", candidate).split())
    if not GROCERY_NAME.fullmatch(name):
        return None
    words = re.findall(r"[a-z]+", name.casefold())
    if words[-1] in GROCERY_ENDINGS and NON_PRODUCT_WORDS.isdisjoint(words):
        return candidate
    return None


class Strict(BaseModel):
    model_config = ConfigDict(strict=True)


class Price(Strict):
    offerPrice: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)


class Variation(Strict):
    spinId: str = Field(min_length=1, max_length=256)
    skuId: str = Field(min_length=1, max_length=256)
    quantityDescription: str = Field(min_length=1, max_length=120)
    displayName: str = Field(min_length=1, max_length=240)
    brandName: str | None = Field(default=None, max_length=120)
    price: Price
    isInStockAndAvailable: bool


class Product(Strict):
    brand: str | None = Field(default=None, max_length=120)
    inStock: bool
    isAvail: bool
    variations: list[Variation]


class SearchPage(Strict):
    products: list[Product]
    similarProducts: list[Product] | None = None


class Pack(Strict):
    spin_id: str
    sku_id: str
    name: str
    brand: str
    size: str
    price_paise: int
    available: bool

    @property
    def identity(self) -> tuple[str, str]:
        return self.spin_id, self.sku_id

    @property
    def label(self) -> str:
        name = self.name
        if self.brand and self.brand.casefold() not in name.casefold():
            name = f"{self.brand} {name}"
        return f"{name} ({self.size})"

    @property
    def listing(self) -> str:
        return f"{self.label}, {rupees(self.price_paise)}"


class ListedPack(Strict):
    query: str
    pack: Pack


class SearchChoices(Strict):
    query: str
    address_id: str
    packs: list[Pack] = Field(max_length=3)
    alternative: bool


def rupees(paise: int) -> str:
    whole, remainder = divmod(paise, 100)
    return f"₹{whole}.{remainder:02d}" if remainder else f"₹{whole}"


def variants(products: list[Product]) -> list[Pack]:
    return [
        Pack(
            spin_id=item.spinId,
            sku_id=item.skuId,
            name=" ".join(item.displayName.split()),
            brand=" ".join((item.brandName or product.brand or "").split()),
            size=" ".join(item.quantityDescription.split()),
            price_paise=int((Decimal(str(item.price.offerPrice)) * 100).quantize(
                Decimal(1), rounding=ROUND_HALF_UP,
            )),
            available=product.inStock and product.isAvail and item.isInStockAndAvailable,
        )
        for product in products for item in product.variations
    ]


def pack_sizes(text: str) -> set[tuple[Decimal, str]]:
    scale = {"kg": (1000, "g"), "l": (1000, "ml"), "g": (1, "g"), "ml": (1, "ml")}
    sizes = set()
    for quantity, unit in PACK.findall(text.casefold()):
        factor, base = scale.get(unit, (1, "pcs"))
        sizes.add((Decimal(quantity) * factor, base))
    return sizes


def words(text: str) -> set[str]:
    return {word.removesuffix("s") if len(word) > 3 else word for word in re.findall(r"\w+", text.casefold())}


def rank(query: str, address_id: str, page: SearchPage) -> SearchChoices:
    requested_sizes = pack_sizes(query)
    requested_words = words(PACK.sub(" ", query))
    exact: list[Pack] = []
    alternatives: list[Pack] = []
    seen: set[tuple[str, str]] = set()
    primary = variants(page.products)
    for index, pack in enumerate(primary + variants(page.similarProducts or [])):
        if not pack.available or pack.identity in seen:
            continue
        seen.add(pack.identity)
        matches = (
            index < len(primary)
            and requested_words <= words(f"{pack.name} {pack.brand}")
            and (not requested_sizes or requested_sizes <= pack_sizes(pack.size))
        )
        (exact if matches else alternatives).append(pack)
    return SearchChoices(
        query=query, address_id=address_id, packs=(exact or alternatives)[:3],
        alternative=not exact and bool(alternatives),
    )


def describe_changes(
    items: list[ListedPack], results: dict[str, SearchPage],
) -> tuple[list[ListedPack], list[str]]:
    indexed = {
        query: {pack.identity: pack for pack in variants(page.products + (page.similarProducts or []))}
        for query, page in results.items()
    }
    updated = []
    changes = []
    for item in items:
        previous = item.pack
        current = indexed[item.query.casefold()].get(previous.identity)
        if current is None:
            changes.append(f"{previous.label}: I couldn’t confirm this pack here.")
        elif not current.available:
            changes.append(f"{previous.label}: unavailable here.")
        else:
            if not previous.available:
                changes.append(f"{current.label}: available again at {rupees(current.price_paise)}.")
            elif current.price_paise != previous.price_paise:
                changes.append(
                    f"{current.label}: {rupees(previous.price_paise)} → {rupees(current.price_paise)}."
                )
        updated.append(ListedPack(
            query=item.query, pack=current if current is not None else previous.model_copy(update={"available": False}),
        ))
    return updated, changes
