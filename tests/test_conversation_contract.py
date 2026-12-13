"""Validate the interpreter's untrusted conversation plan before dispatch."""

import pytest
from pydantic import ValidationError

from grocer_backend.conversation import ConversationPlan


def test_independent_actions_and_conditional_group_are_distinct():
    plan = ConversationPlan.model_validate({
        "groups": [
            {"dependent": False, "actions": [
                {"kind": "cart_change", "reference": "milk", "quantity": 2},
            ]},
            {"dependent": True, "actions": [
                {"kind": "cart_add", "reference": "bread", "quantity": None},
                {"kind": "cart_add", "reference": "eggs", "quantity": None},
            ]},
        ],
        "question": None,
    })
    assert not plan.groups[0].dependent
    assert plan.groups[1].dependent
    assert [action.reference for action in plan.groups[1].actions] == ["bread", "eggs"]


def test_interpreter_cannot_supply_provider_ids_or_checkout_authority():
    with pytest.raises(ValidationError):
        ConversationPlan.model_validate({
            "groups": [{"dependent": False, "actions": [{
                "kind": "checkout", "reference": None, "quantity": None,
                "provider_id": "invented", "approved": True,
            }]}], "question": None,
        })


def test_conditional_action_cannot_be_dispatched_as_one_independent_action():
    with pytest.raises(ValidationError):
        ConversationPlan.model_validate({
            "groups": [{"dependent": True, "actions": [
                {"kind": "cart_add", "reference": "bread", "quantity": 1},
            ]}], "question": None,
        })
    with pytest.raises(ValidationError):
        ConversationPlan.model_validate({
            "groups": [{"dependent": False, "actions": [
                {"kind": "cart_add", "reference": "bread", "quantity": 1},
                {"kind": "cart_add", "reference": "eggs", "quantity": 1},
            ]}], "question": None,
        })


def test_invalid_interpretation_does_not_echo_reference_in_validation_error():
    with pytest.raises(ValidationError) as error:
        ConversationPlan.model_validate({
            "groups": [{"dependent": False, "actions": [{
                "kind": "cart_change", "reference": "private text", "quantity": "two",
            }]}], "question": None,
        })
    assert "private text" not in str(error.value)
    assert "two" not in str(error.value)


def test_safety_class_is_assigned_by_python_not_the_interpreter():
    from grocer_backend.conversation import ConversationAction

    assert ConversationAction(kind="search", reference="milk", quantity=None).safety_class == "read"
    assert ConversationAction(kind="cart_add", reference="milk", quantity=1).safety_class == "basket"
    assert ConversationAction(kind="address_delete", reference="office", quantity=None).safety_class == "account"
    assert ConversationAction(kind="checkout", reference=None, quantity=None).safety_class == "money"
    with pytest.raises(ValidationError):
        ConversationAction.model_validate({
            "kind": "checkout", "reference": None, "quantity": None, "safety_class": "read",
        })


def test_linked_request_can_express_a_precondition_without_inventing_a_write():
    plan = ConversationPlan.model_validate({
        "groups": [{"dependent": True, "actions": [
            {"kind": "cart_add", "reference": "bread", "quantity": 1},
        ], "conditions": [{"kind": "available", "reference": "eggs"}]}],
        "question": None,
    })
    assert plan.groups[0].conditions[0].reference == "eggs"
    assert [action.reference for action in plan.groups[0].actions] == ["bread"]


def test_full_shown_product_label_fits_in_reference():
    label = "Wholegrain " + "bread " * 30 + "(500 g)"
    plan = ConversationPlan.model_validate({
        "groups": [{"dependent": False, "actions": [
            {"kind": "cart_add", "reference": label, "quantity": 1},
        ]}], "question": None,
    })
    assert plan.groups[0].actions[0].reference == label


def test_address_selection_distinguishes_this_shop_from_a_new_default():
    from grocer_backend.conversation import ConversationAction

    today = ConversationAction(kind="address_select", reference="office", quantity=None)
    default = ConversationAction(kind="address_select_default", reference="office", quantity=None)
    assert today.kind != default.kind
    assert default.safety_class == "account"


def test_notification_and_privacy_requests_keep_their_specific_action():
    from grocer_backend.conversation import ConversationAction

    stop = ConversationAction(kind="notifications_disable", reference=None, quantity=None)
    delete = ConversationAction(kind="privacy_delete", reference=None, quantity=None)
    assert stop.safety_class == "account"
    assert delete.safety_class == "account"
