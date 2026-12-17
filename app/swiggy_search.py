from pydantic import BaseModel, ConfigDict, ValidationError, field_validator


class SwiggyToolError(Exception):
    pass


class ErrorDetail(BaseModel):
    model_config = ConfigDict(strict=True)

    message: str


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore")


class Badge(StrictModel):
    type: str
    text: str
    backgroundColor: str | None = None


class Price(StrictModel):
    mrp: float
    offerPrice: float
    unitLevelPrice: str | None = None


class Rating(StrictModel):
    value: str
    count: str


class Sla(StrictModel):
    value: str
    unit: str


class Variation(StrictModel):
    spinId: str
    skuId: str
    quantityDescription: str
    displayName: str
    brandName: str
    price: Price
    isInStockAndAvailable: bool
    imageUrl: str | None = None
    rating: Rating | None = None
    sla: Sla | None = None
    vegClassifier: str | None = None
    maxQuantity: float | None = None
    maxQuantityMessage: str | None = None


class SearchProduct(StrictModel):
    displayName: str
    brand: str
    inStock: bool
    isAvail: bool
    productId: str
    parentProductId: str
    isPromoted: bool | None = None
    badges: list[Badge] | None = None
    variations: list[Variation]


class SearchData(StrictModel):
    nextOffset: str
    products: list[SearchProduct]
    similarProducts: list[SearchProduct] | None = None


class SearchSuccess(StrictModel):
    success: bool
    data: SearchData
    message: str | None = None

    @field_validator("success")
    @classmethod
    def must_succeed(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Expected successful response")
        return value


def parse_search_response(response: object) -> SearchData:
    if isinstance(response, dict) and response.get("success") is False:
        try:
            error = ErrorDetail.model_validate(response.get("error"))
        except ValidationError:
            raise SwiggyToolError("Unknown Swiggy error") from None
        raise SwiggyToolError(error.message)
    return SearchSuccess.model_validate(response).data
