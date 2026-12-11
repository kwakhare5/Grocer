"""Provider boundary for managing the shopper's own saved addresses."""

from collections.abc import Awaitable, Callable
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints

AddressCall = Callable[[str, dict[str, JsonValue]], Awaitable[JsonValue]]
AddressId = Annotated[str, StringConstraints(min_length=1, max_length=256, pattern=r"^\S+$")]


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, hide_input_in_errors=True)


class NewAddress(_Strict):
    """Structured fields extracted from a shopper-confirmed delivery address."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_address: str = Field(min_length=1, max_length=500, serialization_alias="fullAddress")
    address_line: str = Field(min_length=1, max_length=200, serialization_alias="addressLine")
    address_line2: str = Field(max_length=200, serialization_alias="addressLine2")
    locality: str | None = Field(default=None, min_length=1, max_length=120)
    city: str = Field(min_length=1, max_length=120)
    postal_code: str = Field(pattern=r"^[1-9][0-9]{5}$", serialization_alias="postalCode")
    category: Literal["HOME", "WORK", "OFFICE", "FRIENDS_AND_FAMILY", "OTHER"] = Field(
        serialization_alias="addressCategory",
    )
    address_tag: str | None = Field(default=None, min_length=1, max_length=80, serialization_alias="addressTag")
    user_name: str = Field(min_length=1, max_length=120, serialization_alias="userName")
    user_phone: str = Field(pattern=r"^\+?[1-9][0-9]{9,14}$", serialization_alias="userPhone")


class _CreatedAddress(_Strict):
    address_id: AddressId = Field(alias="addressId")


class _DeletedAddress(_Strict):
    status_code: int = Field(alias="statusCode", ge=200, lt=300)
    status_message: str = Field(alias="statusMessage", min_length=1)


class AddressConfirmationRequired(ValueError):
    """Deletion needs confirmation of the exact saved address."""


class SwiggyAddressManagement:
    def __init__(self, call: AddressCall) -> None:
        self._call = call

    async def create(self, address: NewAddress) -> str:
        result = await self._call(
            "create_address", address.model_dump(mode="json", by_alias=True, exclude_none=True),
        )
        return _CreatedAddress.model_validate(result).address_id

    async def delete(self, address_id: str, *, confirmed_address_id: str | None) -> None:
        if not address_id or address_id != confirmed_address_id:
            raise AddressConfirmationRequired("Confirm the exact saved address before deleting it")
        payload = _CreatedAddress.model_validate({"addressId": address_id})
        result = await self._call("delete_address", {"addressId": payload.address_id})
        _DeletedAddress.model_validate(result)
