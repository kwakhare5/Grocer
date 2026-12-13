"""Untrusted interpretations of shopper requests, before provider binding.

This contract describes requests only. It has no fields for provider identifiers,
private address fields, consent, or authority to execute a write.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ConversationAction(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    kind: Literal[
        "search", "more_options", "cart_read", "cart_add", "cart_remove",
        "cart_change", "cart_clear", "address_list", "address_select", "address_select_default",
        "address_create", "address_delete", "reconnect", "history", "tracking",
        "reorder", "checkout", "notifications", "notifications_enable", "notifications_disable",
        "support", "preferences",
        "privacy", "privacy_delete", "unsupported",
    ]
    reference: str | None = Field(max_length=500)
    quantity: int | None = Field(ge=1, le=100)

    @property
    def safety_class(self) -> Literal["read", "basket", "account", "money", "blocked"]:
        if self.kind in {"search", "more_options", "cart_read", "address_list", "history", "tracking"}:
            return "read"
        if self.kind in {"cart_add", "cart_remove", "cart_change", "cart_clear", "reorder"}:
            return "basket"
        if self.kind == "checkout":
            return "money"
        if self.kind in {
            "address_select", "address_select_default", "address_create", "address_delete", "reconnect",
            "notifications", "notifications_enable", "notifications_disable",
            "support", "preferences", "privacy", "privacy_delete",
        }:
            return "account"
        return "blocked"


class ActionCondition(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    kind: Literal["available"]
    reference: str = Field(min_length=1, max_length=500)


class ActionGroup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    dependent: bool
    actions: list[ConversationAction] = Field(min_length=1, max_length=8)
    conditions: list[ActionCondition] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def check_group(self) -> "ActionGroup":
        if self.dependent and len(self.actions) < 2 and not self.conditions:
            raise ValueError("a dependent group needs at least two actions")
        if not self.dependent and (len(self.actions) != 1 or self.conditions):
            raise ValueError("independent actions must be in separate groups")
        return self


class ConversationPlan(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)

    groups: list[ActionGroup] = Field(max_length=8)
    question: str | None = Field(max_length=240)
