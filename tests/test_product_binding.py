"""Check that named references bind to the exact entities shown to the shopper."""

from grocer_backend.cart import CartItem
from grocer_backend.product_binding import bind_named_product
from grocer_backend.products import Pack


def test_bind_shown_pack_using_case_and_whitespace_normalized_label() -> None:
    shown = Pack(
        spin_id="provider-spin",
        sku_id="provider-sku",
        name="Whole Milk",
        brand="Dairy",
        size="500 ml",
        price_paise=4000,
        available=True,
    )

    assert bind_named_product("  DAIRY\tWhole Milk (500 ml)  ", [shown]) is shown


def test_bind_shown_cart_row_by_title_without_variant() -> None:
    shown = CartItem(
        spin_id="provider-spin",
        sku_id="provider-sku",
        store_id="provider-store",
        quantity=2,
        name="Milk",
        variant="500 ml",
    )

    assert bind_named_product("milk", [shown]) is shown


def test_ambiguous_cart_title_requires_exact_variant() -> None:
    small = CartItem(spin_id="spin-small", sku_id="sku-small", quantity=1, name="Milk", variant="500 ml")
    large = CartItem(spin_id="spin-large", sku_id="sku-large", quantity=1, name="milk", variant="1 L")

    assert bind_named_product("milk", [small, large]) is None
    assert bind_named_product("Milk (1 L)", [small, large]) is large


def test_duplicate_cart_labels_from_distinct_stores_are_ambiguous() -> None:
    first_store = CartItem(
        spin_id="spin", sku_id="sku", store_id="one", quantity=1, name="Milk", variant="500 ml",
    )
    second_store = CartItem(
        spin_id="spin", sku_id="sku", store_id="two", quantity=1, name="Milk", variant="500 ml",
    )

    assert bind_named_product("Milk (500 ml)", [first_store, second_store]) is None


def test_pack_references_cannot_match_unshown_packs_partial_names_or_provider_ids() -> None:
    shown = Pack(
        spin_id="provider-spin", sku_id="provider-sku", name="Whole Milk", brand="Dairy",
        size="500 ml", price_paise=4000, available=True,
    )

    assert bind_named_product("Dairy Whole Milk", [shown]) is shown
    for unbound in ("", "  ", "milk", "Whole Milk", "provider-sku", "Dairy Whole Milk (1 L)"):
        assert bind_named_product(unbound, [shown]) is None
    assert bind_named_product("Dairy Whole Milk (500 ml)", []) is None
