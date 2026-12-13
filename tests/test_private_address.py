import pytest

from grocer_backend.private_address import PrivateAddressDraft


def test_shopper_can_answer_one_field_at_a_time_in_plain_english():
    draft = PrivateAddressDraft()
    assert draft.question == "What’s the street address, including the flat or house number if there is one?"

    draft = draft.accept("It's Flat 2B, Sample Street.")
    assert draft.question == "Which city is it in?"
    draft = draft.accept("The city is Pune.")
    assert draft.question == "What’s the six-digit PIN code?"
    draft = draft.accept("It's 411001")
    assert draft.question == "What name is on your Swiggy account?"
    draft = draft.accept("My name is Sample Shopper.")
    assert draft.question == "What phone number is on your Swiggy account?"
    draft = draft.accept("You can use +91 90000 00000.")
    assert draft.question == "How should I label this address in Swiggy?"
    draft = draft.accept("It's my home.")

    assert draft.question is None
    address = draft.address
    assert address is not None
    assert address.full_address == "Flat 2B, Sample Street, Pune 411001"
    assert address.address_line == "Flat 2B, Sample Street"
    assert address.address_line2 == ""
    assert address.city == "Pune"
    assert address.postal_code == "411001"
    assert address.user_name == "Sample Shopper"
    assert address.user_phone == "+919000000000"
    assert address.category == "HOME"


def test_address_draft_can_collect_named_details_out_of_order():
    draft = PrivateAddressDraft().accept(
        "I'd like to add an address. My phone is 9000000000, my name is Sample Shopper, "
        "the city is Pune and the PIN is 411001. Save it as work.",
        allow_unlabeled=False,
    )
    assert draft.question == PrivateAddressDraft().question
    assert draft.address is None

    draft = draft.accept("The address is Flat 2B, Sample Street, landmark: Sample Library.")
    address = draft.address
    assert address is not None
    assert address.full_address == "Flat 2B, Sample Street, Sample Library, Pune 411001"
    assert address.category == "WORK"


@pytest.mark.parametrize("message", ["I'm not sure.", "Can you find milk?", "Sure", "home or work"])
def test_ambiguous_reply_does_not_get_saved_as_street(message):
    draft = PrivateAddressDraft()
    assert draft.accept(message) == draft


def test_invalid_and_conflicting_values_leave_the_question_open():
    draft = PrivateAddressDraft().accept("123 Sample Street", allow_unlabeled=True)
    draft = draft.accept("city is Pune and city is Mumbai, PIN is 011001")
    assert draft.question == "Which city is it in?"
    draft = draft.accept("Mumbai")
    assert draft.question == "What’s the six-digit PIN code?"
    draft = draft.accept("400001, name is Sample Shopper")
    assert draft.question == "What phone number is on your Swiggy account?"
    assert draft.accept("123456").question == draft.question


def test_draft_round_trip_keeps_private_values_out_of_repr():
    draft = PrivateAddressDraft().accept("123 Sample Street").accept("Pune").accept("411001")
    assert "Sample Street" not in repr(draft)
    assert "411001" not in repr(draft)
    assert PrivateAddressDraft.model_validate_json(draft.model_dump_json()) == draft


def test_full_street_and_pin_are_kept_while_city_is_confirmed():
    draft = PrivateAddressDraft().accept("Flat 2B, Sample Street, Andheri 400053")
    assert draft.question == "Which city is it in?"
    draft = draft.accept("Mumbai")
    assert draft.question == "What name is on your Swiggy account?"
    draft = draft.accept("Sample Shopper").accept("9000000000").accept("home")
    address = draft.address
    assert address is not None
    assert address.address_line == "Flat 2B, Sample Street, Andheri"
    assert address.full_address == "Flat 2B, Sample Street, Andheri, Mumbai 400053"


def test_phone_in_callback_clause_does_not_end_up_in_the_address():
    draft = PrivateAddressDraft().accept("Flat 2B, Sample Street, call me on 90000 00000")
    assert draft.address_line == "Flat 2B, Sample Street"
    assert draft.user_phone is None
    draft = draft.accept("Pune").accept("411001").accept("Sample Shopper")
    assert draft.question == "What phone number is on your Swiggy account?"


@pytest.mark.parametrize("message", [
    "Flat 2B, Sample Street, 90000-00000",
    "Flat 2B, Sample Street, (+91) 90000 00000",
    "Flat 2B, Sample Street, landmark is Library 90000-00000",
])
def test_unrecognized_phone_format_is_never_retained_in_the_street_or_landmark(message):
    draft = PrivateAddressDraft().accept(message)
    assert "90000" not in draft.model_dump_json()


@pytest.mark.parametrize("message", ["23 Sample Street, Pune 411001, Home", "23 Sample Street, Pune, 411001, Home"])
def test_pin_and_suggested_label_are_kept_without_guessing_city(message):
    draft = PrivateAddressDraft().accept(message)
    assert draft.question == "Which city is it in?"
    draft = draft.accept("Pune").accept("Sample Shopper").accept("90000 00000")
    address = draft.address
    assert address is not None
    assert address.full_address == "23 Sample Street, Pune 411001"
    assert address.category == "HOME"


def test_shopper_can_shorten_an_oversized_full_address():
    draft = PrivateAddressDraft().accept("23 " + "A" * 190)
    draft = draft.accept(
        "landmark is " + "B" * 200 + ", city is " + "C" * 120
        + ", PIN is 411001, name is Sample Shopper, phone is 90000 00000, label is home",
    )
    assert draft.address is None
    assert draft.question == "The full address is too long for Swiggy. Can you shorten the street address?"
    assert draft.accept("23 Sample Street").address is not None


def test_inline_pin_conflicting_with_earlier_pin_prompts_for_city_and_pin():
    draft = PrivateAddressDraft().accept("city is Pune, PIN is 411001")
    draft = draft.accept("Flat 2B, Sample Street, Mumbai 400053")
    assert draft.question == "Which city is it in?"
    assert draft.postal_code is None
    draft = draft.accept("Mumbai")
    assert draft.question == "What’s the six-digit PIN code?"
    assert draft.accept("400053").question == "What name is on your Swiggy account?"


def test_explicit_city_and_pin_can_correct_earlier_values():
    draft = PrivateAddressDraft().accept("city is Pune, PIN is 411001")
    draft = draft.accept("Flat 2B, Sample Street, Mumbai 400053, city is Mumbai, PIN is 400053")
    assert draft.city == "Mumbai"
    assert draft.postal_code == "400053"
    assert draft.question == "What name is on your Swiggy account?"


def test_explicit_pin_change_with_a_new_street_rechecks_previous_city():
    draft = PrivateAddressDraft().accept("city is Pune, PIN is 411001")
    draft = draft.accept("The address is Flat 2B, Sample Street, Mumbai, PIN is 400053")
    assert draft.question == "Which city is it in?"
    assert draft.postal_code == "400053"
    assert draft.accept("Mumbai").question == "What name is on your Swiggy account?"


@pytest.mark.parametrize("message", [
    "Sample House, and show my cart",
    "Sample House apikey: EXAMPLEONLY",
    "Sample House, use OTP 1234",
])
def test_address_draft_does_not_save_mixed_requests_or_secrets(message):
    draft = PrivateAddressDraft().accept(message)
    assert draft.address_line is None
    assert draft.question is not None


@pytest.mark.parametrize("message", [
    "Sample Street, and find milk",
    "Sample Street, and add milk to my cart",
    "Sample Street, payment UPI sample@example.test",
])
def test_address_draft_rejects_embedded_shopping_and_payment(message):
    assert PrivateAddressDraft().accept(message).address_line is None

@pytest.mark.parametrize("value", [
    "Flat 2B, Sample Street; please cancel my order",
    "Sample Street, security code 837",
    "Sample Street, pin for the card is 7410",
    "Sample Street, and I need milk",
    "Sample Street please cancel my order",
    "Sample Street, Sector 43 and I need milk",
    "Sample Street, note the gate code is 837",
])
def test_address_rejects_unconsumed_prose_and_secret_fields(value):
    draft = PrivateAddressDraft()
    assert draft.accept(value) == draft
    assert draft.accept(f"The address is {value}") == draft


@pytest.mark.parametrize("value", [
    "near Sample Library please cancel my order",
    "Sample Library, security code 837",
    "Sample Library west entrance and I need milk",
])
def test_landmark_rejects_unconsumed_prose_and_secrets(value):
    draft = PrivateAddressDraft().accept("Sample Street")
    assert draft.accept(f"The landmark is {value}") == draft


@pytest.mark.parametrize("value", [
    "12/3, Ashok Nagar Main Rd, 2nd Cross",
    "23, sample street",
    "2B Baker Street, behind the Sample Library",
    "B-402, Green Homes, Sector 43, Gurugram",
    "फ्लैट २बी, महात्मा गांधी मार्ग, पुणे",
])
def test_street_accepts_common_address_shapes(value):
    assert PrivateAddressDraft().accept(value).address_line == value


def test_landmark_accepts_a_natural_location():
    draft = PrivateAddressDraft().accept("landmark is opposite the Sample Library")
    assert draft.address_line2 == "opposite the Sample Library"
