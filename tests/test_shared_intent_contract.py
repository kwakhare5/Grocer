"""The shopping contract preserves meaning and binds proposals to source text."""

import json

import httpx
import pytest

from grocer_backend.conversation_interpreter import GroqConversationInterpreter
from grocer_backend.shared_shopping import (
    SharedAction,
    SharedContext,
    SharedGroup,
    SharedPlan,
    ShoppingRequest,
)
from grocer_backend.shopping_projection import ShoppingIssue


def make_action(kind, text, *, reference=None, quantity=None, count=None):
    return SharedAction(
        kind=kind, source=text, query=None, target=None, target_source=reference, quantity=quantity,
        quantity_source=count, unit="packs" if quantity is not None else None,
        unit_source="packs" if quantity is not None else None,
    )


def make_plan(*actions):
    return SharedPlan(
        groups=[SharedGroup(actions=[action], conditions=[], dependent=False) for action in actions],
        needs_clarification=False,
    )


def test_distinct_cart_effects_preserve_a_whole_list():
    first = "Chuck two more packs of oat milk in there"
    second = "and ditch the crackers"
    context = SharedContext(message=f"{first}, {second}.", cart_item=None)
    add = make_action("cart_add", first, reference="oat milk", quantity=2, count="two")
    remove = make_action("cart_remove", second, reference="crackers")
    assert make_plan(add, remove).independent_cart_actions(context) == (add, remove)


def test_missing_scope_and_invented_counts_cannot_reach_cart_offers():
    source = "Chuck two packs of oat milk in there"
    ordinary = SharedContext(message=source, cart_item=None)
    conditional = SharedContext(message=f"{source} if eggs are available", cart_item=None)
    valid = make_action("cart_add", source, reference="oat milk", quantity=2, count="two")
    wrong_count = make_action("cart_add", source, reference="oat milk", quantity=3, count="two")
    assert make_plan(valid).independent_cart_actions(conditional) is None
    assert make_plan(wrong_count).independent_cart_actions(ordinary) is None


def test_evidence_does_not_classify_read_questions_by_keyword():
    text = "Check if oat milk is available"
    search = SharedAction(
        kind="search", source=text, query="oat milk", target=None, target_source=None, quantity=None, unit=None,
    )
    assert make_plan(search).has_complete_evidence(text)


def test_relative_count_preserves_a_hyphenated_number():
    message = "Chuck twenty-two packs of oat milk in there"
    context = SharedContext(message=message, cart_item=None)
    accurate = make_action("cart_add", message, reference="oat milk", quantity=22, count="twenty-two")
    isolated_suffix = make_action("cart_add", message, reference="oat milk", quantity=2, count="two")
    assert make_plan(accurate).independent_cart_actions(context) == (accurate,)
    assert make_plan(isolated_suffix).independent_cart_actions(context) is None


@pytest.mark.parametrize("count", ["2.5", "-2", "2/3"])
def test_non_integer_quantity_is_not_a_pack_count(count):
    message = f"Chuck {count} packs of oat milk in there"
    context = SharedContext(message=message, cart_item=None)
    coerced = make_action("cart_add", message, reference="oat milk", quantity=2, count="2")
    assert make_plan(coerced).independent_cart_actions(context) is None


def test_alternate_units_cannot_be_invented_as_packs():
    message = "Chuck two cartons of oat milk in there"
    context = SharedContext(message=message, cart_item=None)
    cartons = make_action("cart_add", message, reference="oat milk", quantity=2, count="two")
    invented = cartons.model_copy(update={"unit_source": "cartons"})
    assert make_plan(cartons).independent_cart_actions(context) is None
    assert make_plan(invented).independent_cart_actions(context) is None


def test_number_inside_product_name_is_not_a_requested_quantity():
    message = "Add packs of Seven Up"
    context = SharedContext(message=message, cart_item=None)
    proposal = make_action("cart_add", message, reference="Seven Up", quantity=7, count="Seven")
    assert make_plan(proposal).independent_cart_actions(context) is None


@pytest.mark.parametrize("public", [
    "Could you snag two packs of crunchy crackers?",
    "Which sizes of yogurt are on offer right now?",
])
@pytest.mark.asyncio
async def test_adapter_preserves_cleared_wording_and_withholds_private_context(public):
    # A provider outage reveals the outgoing body without simulating model decisions.
    seen = []

    def unavailable(request):
        seen.append(json.loads(json.loads(request.content)["messages"][-1]["content"]))
        return httpx.Response(503)

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(unavailable))
    private = "Send the cart to 42 Sample Road."
    assert await adapter.interpret_shopping(
        SharedContext(message=public, cart_item=None)
    ) is ShoppingIssue.UNAVAILABLE
    assert await adapter.interpret_shopping(
        SharedContext(message=private, cart_item=None)
    ) is ShoppingIssue.PRIVATE
    assert seen == [{"message": public, "cart_item": None}]


@pytest.mark.parametrize("pack_unit", ["packs", "Packs"])
@pytest.mark.asyncio
async def test_adapter_turns_a_short_shopping_list_into_grounded_actions(pack_unit):
    add_source = f"Add two more {pack_unit} of milk"
    message = f"{add_source}, make oats four packs, and show my bill."
    response = {"actions": [
        {"kind": "cart_add", "source": add_source, "item": "milk", "count": "two", "unit": pack_unit},
        {"kind": "cart_set", "source": "make oats four packs", "item": "oats", "count": "four", "unit": "packs"},
        {"kind": "cart_read", "source": "and show my bill"},
    ]}

    def complete(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(response),
        }}]})

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(complete))
    context = SharedContext(message=message, cart_item=None)
    plan = await adapter.interpret_shopping(context)
    assert isinstance(plan, SharedPlan)
    actions = plan.independent_cart_actions(context)
    assert actions is not None
    assert [(action.kind, action.target_source, action.quantity) for action in actions] == [
        ("cart_add", "milk", 2), ("cart_set", "oats", 4),
    ]
    [bill] = plan.groups[-1].actions
    assert bill.kind == "cart_read" and bill.has_read_evidence()


def test_ignored_clause_cannot_authorize_cart_offer():
    source = "Add two packs of milk"
    condition = "only if eggs are available"
    cart_change = make_action("cart_add", source, reference="milk", quantity=2, count="two")
    ignored = make_action("ignore", condition)
    context = SharedContext(message=f"{source} {condition}", cart_item=None)
    plan = make_plan(cart_change, ignored)
    assert plan.has_complete_evidence(context.message)
    assert plan.independent_cart_actions(context) is None


@pytest.mark.parametrize("extra", [
    {"item": "milk"},
    {"reference": True},
    {"count": "two", "unit": "packs"},
    {"unit": "packs"},
])
def test_clear_proposal_rejects_pack_arguments(extra):
    with pytest.raises(ValueError):
        ShoppingRequest(kind="cart_clear", source="Empty the whole cart.", **extra).to_group()


def test_clear_proposal_requires_standalone_exact_evidence():
    source = "Empty the whole cart."
    action = make_action("cart_clear", source)
    plan = make_plan(action)
    assert plan.independent_cart_actions(SharedContext(message=source, cart_item=None)) == (action,)
    mixed = make_plan(action, make_action("cart_read", "Show my bill."))
    assert mixed.independent_cart_actions(
        SharedContext(message=source + " Show my bill.", cart_item=None)
    ) is None
    group = ShoppingRequest(kind="cart_clear", source=source, linked=True).to_group()
    assert SharedPlan(groups=[group], needs_clarification=False).independent_cart_actions(
        SharedContext(message=source, cart_item=None)
    ) is None


@pytest.mark.asyncio
async def test_adapter_rejects_numeric_reference_flag():
    message = "Add two packs of milk"

    def complete(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"actions": [{
                "kind": "cart_add", "source": message, "item": "milk", "count": "two", "unit": "packs",
                "reference": 1,
            }]}),
        }}]})

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(complete))
    assert await adapter.interpret_shopping(
        SharedContext(message=message, cart_item="cart_item")
    ) is ShoppingIssue.UNAVAILABLE


@pytest.mark.asyncio
@pytest.mark.parametrize(("message", "item", "expected"), [
    ("Look up milk and tell me what I owe", "milk", ("search", "cart_read")),
    ("Look up milk and tell me what I owe", "oat milk", None),
    ("Don't look up milk", "milk", None),
    ("Show only milk below Rs 80", "milk", None),
    ("Is milk cheaper than eggs?", "milk", None),
    ("Look up milk only if eggs are available", "milk", None),
    ("Look up milk. Actually, just show the bill.", "milk", None),
])
async def test_compact_read_adapter_checks_grounding_and_scope_once(message, item, expected):
    calls = []

    def complete(request):
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"reads": [{"kind": "search", "item": item}, {"kind": "cart_read"}]}),
        }}]})

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(complete))
    context = SharedContext(message=message, cart_item=None)
    plan = await adapter.interpret_shopping(context)
    assert len(calls) == 1
    if expected is None:
        assert plan is ShoppingIssue.UNCLEAR
        return
    assert isinstance(plan, SharedPlan) and plan.compact_reads
    assert plan.has_complete_evidence(message)
    assert tuple(action.kind for group in plan.groups for action in group.actions) == expected
    assert plan.independent_cart_actions(context) is None


@pytest.mark.asyncio
async def test_compact_read_flags_a_missing_independent_clause():
    def complete(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"reads": [{"kind": "search", "item": "milk"}]}),
        }}]})

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(complete))
    plan = await adapter.interpret_shopping(
        SharedContext(message="Look up milk and tell me what I owe", cart_item=None)
    )
    assert isinstance(plan, SharedPlan)
    assert plan.needs_clarification


@pytest.mark.parametrize("verify", [False, True])
@pytest.mark.asyncio
async def test_catalog_add_alias_only_leaves_with_eligible_context(verify):
    source = "Add a pack of that one"
    seen = []

    def complete(request):
        seen.append(json.loads(json.loads(request.content)["messages"][-1]["content"]))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps({"actions": [{
                "kind": "cart_add", "source": source, "item": "that one", "count": "a", "unit": "pack",
                "reference": "catalog_item",
            }]}),
        }}]})

    adapter = GroqConversationInterpreter("synthetic-key", httpx.MockTransport(complete))
    eligible = SharedContext(message=source, cart_item=None, catalog_item="catalog_item")
    plan = await adapter.interpret_shopping(eligible, verify_cart_request=verify)
    assert isinstance(plan, SharedPlan)
    actions = plan.independent_cart_actions(eligible)
    assert actions is not None
    [action] = actions
    assert (action.target, action.target_source, action.quantity) == ("catalog_item", "that one", 1)
    missing_catalog = SharedContext(message=source, cart_item="cart_item")
    assert plan.independent_cart_actions(missing_catalog) is None
    assert seen == [{"message": source, "cart_item": None, "catalog_item": "catalog_item"}]


@pytest.mark.parametrize(("kind", "source", "item", "count", "unit"), [
    ("cart_set", "Make that one three packs", "that one", "three", "packs"),
    ("cart_remove", "Remove that one", "that one", None, None),
    ("cart_add", "Add three packs of eggs", "eggs", "three", "packs"),
    ("cart_add", "Add that one", "that one", None, None),
    ("cart_add", "Add pack of that one and a red apple", "that one", "a", "pack"),
    ("cart_add", "Add a red apple and pack that one", "that one", "a", "pack"),
])
def test_catalog_alias_cannot_expand_the_requested_effect(kind, source, item, count, unit):
    proposal = ShoppingRequest(kind=kind, source=source, item=item, count=count, unit=unit, reference="catalog_item")
    context = SharedContext(message=source, cart_item=None, catalog_item="catalog_item")
    plan = SharedPlan(groups=[proposal.to_group()], needs_clarification=False)

    assert plan.independent_cart_actions(context) is None
