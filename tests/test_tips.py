"""Verify which provider pack prices support a unit-price tip."""

import pytest

from grocer_backend.products import (
    Pack,
    Price,
    Product,
    SearchPage,
    Variation,
    variants,
)
from grocer_backend.tips import unit_price_tip


def variation(
    sku: str, size: str, price: float, *, available: bool = True,
    name: str = "Plain Oats", brand: str | None = None,
) -> Variation:
    return Variation(
        spinId=f"spin-{sku}", skuId=sku, quantityDescription=size, displayName=name, brandName=brand,
        price=Price(offerPrice=price), isInStockAndAvailable=available,
    )


def product(*offers: Variation, available: bool = True) -> Product:
    return Product(inStock=available, isAvail=available, variations=list(offers))


def selected(item: Product) -> Pack:
    return variants([item])[0]


def test_tip_compares_grams_and_kilograms_using_current_pack_prices() -> None:
    oats = product(variation("small", "500 g", 40.0), variation("large", "1 kg", 75.0))

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) == (
        "Plain Oats (1 kg) costs ₹75 and is cheaper per gram than Plain Oats (500 g) at ₹40."
    )


@pytest.mark.parametrize(
    ("base_size", "offer_size", "unit"),
    [("500 mL", "1 L", "millilitre"), ("6 count", "12 pieces", "piece")],
)
def test_tip_compares_volume_and_count(
    base_size: str, offer_size: str, unit: str,
) -> None:
    current = product(variation("current", base_size, 40.0), variation("offer", offer_size, 75.0))

    tip = unit_price_tip(SearchPage(products=[current]), selected(current))

    assert tip is not None
    assert f"cheaper per {unit}" in tip


@pytest.mark.parametrize(
    "size",
    ["2 x 500 g", "500 g + 100 g free", "500–750 g", "approx. 1 kg", "500 g or more", "0 g", "1 L", "1 pack"],
)
def test_tip_rejects_unclear_or_incompatible_quantities(size: str) -> None:
    oats = product(variation("base", "500 g", 40.0), variation("offer", size, 1.0))

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


def test_tip_rejects_fractional_piece_count() -> None:
    item = product(variation("base", "1 pc", 40.0), variation("offer", "2.5 pcs", 45.0))

    assert unit_price_tip(SearchPage(products=[item]), selected(item)) is None


@pytest.mark.parametrize("price", [0.0, 75.001, 80.0, 81.0])
def test_tip_needs_positive_exact_prices_and_a_strict_unit_price_improvement(price: float) -> None:
    oats = product(variation("base", "500 g", 40.0), variation("offer", "1 kg", price))

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


def test_tip_needs_availability_for_the_product_and_both_variations() -> None:
    base = variation("base", "500 g", 40.0)
    offer = variation("offer", "1 kg", 75.0)
    unavailable = [
        product(base, offer, available=False),
        product(variation("base", "500 g", 40.0, available=False), offer),
        product(base, variation("offer", "1 kg", 75.0, available=False)),
    ]

    for item in unavailable:
        assert unit_price_tip(SearchPage(products=[item]), selected(item)) is None


def test_tip_does_not_compare_distinct_products_with_identical_names() -> None:
    first = product(variation("base", "500 g", 40.0))
    second = product(variation("offer", "1 kg", 75.0))

    assert unit_price_tip(SearchPage(products=[first, second]), selected(first)) is None
    assert unit_price_tip(SearchPage(products=[first], similarProducts=[second]), selected(first)) is None


def test_tip_rejects_missing_or_changed_selected_pack() -> None:
    oats = product(variation("base", "500 g", 40.0), variation("offer", "1 kg", 75.0))
    stale = product(variation("base", "500 g", 42.0))

    assert unit_price_tip(SearchPage(products=[]), selected(oats)) is None
    assert unit_price_tip(SearchPage(products=[oats]), selected(stale)) is None


def test_tip_rejects_duplicate_provider_identities() -> None:
    base = variation("base", "500 g", 40.0)
    offer = variation("offer", "1 kg", 75.0)
    oats = product(base, offer)

    assert unit_price_tip(SearchPage(products=[oats, product(base)]), selected(oats)) is None
    assert unit_price_tip(SearchPage(products=[oats, product(offer)]), selected(oats)) is None


def test_tip_offers_only_the_lowest_eligible_unit_price() -> None:
    oats = product(
        variation("base", "500 g", 40.0),
        variation("good", "1 kg", 75.0),
        variation("best", "2 kg", 140.0),
        variation("unavailable", "3 kg", 120.0, available=False),
    )

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) == (
        "Plain Oats (2 kg) costs ₹140 and is cheaper per gram than Plain Oats (500 g) at ₹40."
    )


@pytest.mark.parametrize(
    ("name", "brand"),
    [("Chocolate Oats", "Mill"), ("Plain Oats", "Different Mill")],
)
def test_tip_rejects_other_flavors_and_brands_within_one_product(name: str, brand: str) -> None:
    oats = product(
        variation("base", "500 g", 40.0, brand="Mill"),
        variation("offer", "1 kg", 75.0, name=name, brand=brand),
    )

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


def test_tip_accepts_equivalent_pack_names_and_brands_after_normalization() -> None:
    oats = product(
        variation("base", "500 g", 40.0, name="Caf\u00e9 Oats", brand="Morning Mill"),
        variation("offer", "1 kg", 75.0, name="CAFE\u0301  OATS", brand=" MORNING  MILL "),
    )

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is not None


def test_tip_omits_selections_from_similar_products() -> None:
    oats = product(variation("base", "500 g", 40.0), variation("offer", "1 kg", 75.0))

    assert unit_price_tip(SearchPage(products=[], similarProducts=[oats]), selected(oats)) is None


def test_tip_checks_for_duplicate_identities_in_similar_products() -> None:
    base = variation("base", "500 g", 40.0)
    offer = variation("offer", "1 kg", 75.0)
    oats = product(base, offer)

    assert unit_price_tip(SearchPage(products=[oats], similarProducts=[product(base)]), selected(oats)) is None
    assert unit_price_tip(SearchPage(products=[oats], similarProducts=[product(offer)]), selected(oats)) is None


@pytest.mark.parametrize("name", ["Plain Oats 500 g", "Plain Oats 2x500g", "Plain Oats 2×500", "Plain Oats (500 grams)"])
def test_tip_omits_pack_names_that_could_contradict_the_quantity_field(name: str) -> None:
    oats = product(
        variation("base", "500 g", 40.0, name=name),
        variation("offer", "1 kg", 75.0, name=name),
    )

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


@pytest.mark.parametrize(
    ("base_quantity", "offer_quantity"),
    [("500 g", "25.001 kg"), ("500 ml", "25001 ml"), ("12 pieces", "1000000 pieces")],
)
def test_tip_omits_implausibly_large_single_pack_quantities(base_quantity: str, offer_quantity: str) -> None:
    oats = product(
        variation("base", base_quantity, 40.0),
        variation("offer", offer_quantity, 75.0),
    )

    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


@pytest.mark.parametrize("name", ["Plain Oats 500-g", "Plain Oats 500\N{NON-BREAKING HYPHEN}g", "Eggs Pack of 6", "Milk 2 percent"])
def test_tip_rejects_unverified_numbers_in_product_names(name: str) -> None:
    oats = product(
        variation("base", "500 g", 40.0, name=name),
        variation("offer", "1 kg", 75.0, name=name),
    )
    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None


@pytest.mark.parametrize(("size", "offer_size"), [("0.00000000000000000000000001 g", "1 kg"), ("0.5 ml", "1 l")])
def test_tip_rejects_subunit_quantity_without_evidence(size: str, offer_size: str) -> None:
    oats = product(variation("base", size, 40.0), variation("offer", offer_size, 75.0))
    assert unit_price_tip(SearchPage(products=[oats]), selected(oats)) is None
