import pytest
from pydantic import ValidationError

from app.swiggy_search import SwiggyToolError, parse_search_response


def test_provider_failure_is_not_search_data() -> None:
    with pytest.raises(SwiggyToolError, match="Location unavailable"):
        parse_search_response(
            {"success": False, "error": {"message": "Location unavailable"}}
        )
    with pytest.raises(SwiggyToolError, match="Unknown Swiggy error"):
        parse_search_response({"success": False, "data": {"products": []}})


def test_search_preserves_documented_variations_and_similar_products() -> None:
    product = {
        "displayName": "Milk",
        "brand": "Example",
        "inStock": True,
        "isAvail": True,
        "productId": "product-1",
        "parentProductId": "parent-1",
        "variations": [{
            "spinId": "spin-1",
            "skuId": "sku-1",
            "quantityDescription": "500 ml",
            "displayName": "Milk 500 ml",
            "brandName": "Example",
            "price": {"mrp": 30, "offerPrice": 28.5},
            "isInStockAndAvailable": True,
        }],
    }
    result = parse_search_response({
        "success": True,
        "data": {"nextOffset": "10", "products": [product], "similarProducts": [product]},
    })
    assert result.products[0].variations[0].price.offerPrice == 28.5
    assert result.products[0].variations[0].spinId == "spin-1"
    assert result.similarProducts is not None
    assert result.similarProducts[0].productId == "product-1"
    assert result.nextOffset == "10"


@pytest.mark.parametrize("success", [1, "true", None])
def test_non_boolean_success_is_rejected(success: object) -> None:
    with pytest.raises(ValidationError):
        parse_search_response({
            "success": success, "data": {"nextOffset": "", "products": []}
        })


def test_empty_search_is_valid_and_wrong_product_type_is_rejected() -> None:
    result = parse_search_response({
        "success": True, "data": {"nextOffset": "", "products": []}
    })
    assert result.products == []
    assert result.similarProducts is None
    with pytest.raises(ValidationError):
        parse_search_response({
            "success": True, "data": {"nextOffset": "", "products": [{}]}
        })
