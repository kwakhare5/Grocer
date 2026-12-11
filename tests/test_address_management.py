import pytest
from pydantic import JsonValue, ValidationError

from grocer_backend.address_management import (
    AddressConfirmationRequired,
    NewAddress,
    SwiggyAddressManagement,
)

ADDRESS = {
    "full_address": "1 Sample Road, Test City 560001",
    "address_line": "1 Sample Road",
    "address_line2": "",
    "city": "Test City",
    "postal_code": "560001",
    "category": "HOME",
    "user_name": "Test Shopper",
    "user_phone": "9000000000",
}


@pytest.mark.asyncio
async def test_creates_own_address_using_confirmed_fields_and_returns_provider_id():
    async def call(tool: str, arguments: dict[str, JsonValue]) -> JsonValue:
        assert tool == "create_address"
        assert arguments == {
            "fullAddress": ADDRESS["full_address"],
            "addressLine": ADDRESS["address_line"],
            "addressLine2": "",
            "city": ADDRESS["city"],
            "postalCode": ADDRESS["postal_code"],
            "addressCategory": "HOME",
            "userName": ADDRESS["user_name"],
            "userPhone": ADDRESS["user_phone"],
        }
        return {"addressId": "test-address"}

    assert await SwiggyAddressManagement(call).create(NewAddress.model_validate(ADDRESS)) == "test-address"


@pytest.mark.parametrize("invalid", [{"postal_code": "56000"}, {"city": "  "}, {"receiver_name": "Other"}])
def test_rejects_unusable_address_fields(invalid: dict[str, str]):
    with pytest.raises(ValidationError):
        NewAddress.model_validate(ADDRESS | invalid)


@pytest.mark.asyncio
async def test_delete_requires_matching_confirmation_and_rejects_unconfirmed_provider_status():
    calls = []

    async def call(tool: str, arguments: dict[str, JsonValue]) -> JsonValue:
        assert tool == "delete_address"
        assert arguments == {"addressId": "test-address"}
        calls.append(tool)
        return {"statusCode": 200 if len(calls) == 1 else 409, "statusMessage": "Example"}

    adapter = SwiggyAddressManagement(call)
    for confirmed_address_id in (None, "other-address"):
        with pytest.raises(AddressConfirmationRequired):
            await adapter.delete("test-address", confirmed_address_id=confirmed_address_id)
    assert not calls

    await adapter.delete("test-address", confirmed_address_id="test-address")
    with pytest.raises(ValidationError):
        await adapter.delete("test-address", confirmed_address_id="test-address")
    assert len(calls) == 2
