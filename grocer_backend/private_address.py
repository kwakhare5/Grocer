"""Collect private address details locally during the saved-address flow."""

import re
from typing import Literal
from unicodedata import category as unicode_category

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from grocer_backend.address_management import NewAddress

_Field = Literal["address_line", "address_line2", "city", "postal_code", "user_name", "user_phone", "category"]
_QUESTIONS: dict[_Field, str] = {
    "address_line": "What’s the street address, including the flat or house number if there is one?",
    "city": "Which city is it in?",
    "postal_code": "What’s the six-digit PIN code?",
    "user_name": "What name is on your Swiggy account?",
    "user_phone": "What phone number is on your Swiggy account?",
    "category": "How should I label this address in Swiggy?",
}
_LABELS: dict[_Field, str] = {
    "address_line": r"(?:my |the )?(?:street )?address(?: for delivery)?",
    "address_line2": r"(?:the )?(?:landmark|address line 2)",
    "city": r"(?:the )?city",
    "postal_code": r"(?:my |the )?(?:pin(?: code)?|pincode|postal code)",
    "user_name": r"(?:my |the )?(?:swiggy account |account |full )?name",
    "user_phone": r"(?:my |the )?(?:swiggy account |account )?(?:phone(?: number)?|mobile(?: number)?)",
    "category": r"(?:the )?(?:label|category)",
}
_FIELD_SEPARATOR = r"(?:\s+is\s+|\s*:\s*)"
_NAMED_FIELDS = re.compile(r"(?:^|[,\n;.]\s*|\s+and\s+)(?:" + "|".join(
    rf"(?P<{field}>{words}{_FIELD_SEPARATOR})"
    for field, words in _LABELS.items() if field != "category"
) + rf"|(?P<category>{_LABELS['category']}{_FIELD_SEPARATOR}|(?:save|label|mark) (?:it|this|the address) as ))",
    re.IGNORECASE)
_CATEGORIES = {
    "home": "HOME",
    "work": "WORK",
    "office": "OFFICE",
    "friends and family": "FRIENDS_AND_FAMILY",
    "family": "FRIENDS_AND_FAMILY",
    "other": "OTHER",
}
_PIN = re.compile(r"[1-9][0-9]{5}")
_PHONE = re.compile(r"\+?[1-9][0-9]{9,14}")
_INTRO = re.compile(r"^(?:it['’]s |it is |this is |you can use |use )(?:my )?", re.IGNORECASE)
_UNCERTAIN = re.compile(
    r"(?i)^(?:yes|no|sure|ok(?:ay)?|thanks|i(?:'m|’m| am) (?:not sure|unsure)|"
    r"i (?:don't|don’t|do not) know|(?:can|could|would|will) you\b.*|"
    r"(?:please )?(?:find|search|show|cancel|stop|skip|help|add|remove|buy|order)\b.*)$"
    r"|\s(?:or|instead of)\s|[?]",
)
_MIXED_OR_SECRET = re.compile(r"\b(?:otp|passcode|password|cvv|api[ _-]?key|access token|refresh token|card number)\b|\b(?:show|view|clear|change|remove|add)\s+(?:my\s+)?(?:cart|basket|order)\b", re.IGNORECASE)
_STANDALONE_NUMBER = re.compile(r"(?<!\d)\d{6,}(?!\d)")
_GROUPED_PHONE = re.compile(r"\d(?:[\s().+\-\u2010-\u2015]*\d){9}")
_CALLBACK_SUFFIX = re.compile(
    r"(?P<line>.+?)(?:[,;]\s*|\s+and\s+)(?:please\s+)?(?:call|reach) (?:me|us) (?:on|at) "
    r"(?P<phone>[\d\s().+\-\u2010-\u2015]+)",
    re.IGNORECASE,
)
_TRAILING_PIN = re.compile(r"(?P<line>.+,\s*[^,\d]+?)(?:\s*,\s*|\s+)(?P<pin>[1-9][0-9]{5})")
_LOCATION_RELATION = re.compile(
    r"^(?:(?:right |just )?(?:near|opposite|behind|next to|across from|beside|in front of) (?:the )?)",
    re.IGNORECASE,
)
_LOCATION_ID = re.compile(r"(?:[^\W\d_]{1,3}[-/]?)?\d{1,5}(?:[^\W\d_]{1,3}|[-/]\d{1,5})?", re.IGNORECASE)
_UNIT_PREFIXES = frozenset({
    "block", "building", "door", "flat", "floor", "house", "lane", "no", "phase",
    "plot", "sector", "shop", "street", "tower", "unit", "ward", "wing",
    "फ्लैट",
})
_PLACE_TYPES = frozenset({
    "apartments", "area", "avenue", "basti", "building", "chowk", "colony", "complex", "court",
    "cross", "enclave", "entrance", "estate", "extension", "gali", "garden", "gate", "heights",
    "homes", "hospital", "hotel", "kunj", "lane", "library", "layout", "mall", "mandir", "marg",
    "market", "metro", "nagar", "park", "path", "phase", "plaza", "point", "residency", "road", "rd",
    "school", "society", "square", "station", "street", "st", "temple", "tower", "village",
    "चौक", "नगर", "मार्ग",
})
_NON_LOCATION_WORDS = re.compile(
    r"\b(?:i|we|you|my|your|please|need|want|should|could|would|cancel|order|cart|"
    r"stop|send|tell|leave|also|and|then|is|are|have|has|code|security|secret|credential|pin|"
    r"password|passphrase|otp|token|card|payment|upi)\b",
    re.IGNORECASE,
)


def _place_name(words: list[str]) -> bool:
    # Unicode combining marks are part of names in Indian scripts.
    if not words or any(
        not any(char.isalpha() for char in word)
        or not all(char.isalpha() or unicode_category(char).startswith("M") or char in "'’.-" for char in word)
        for word in words
    ):
        return False
    return words[-1].casefold().rstrip(".") in _PLACE_TYPES or all(
        word[0].istitle() or word[0].isupper() or word[0].lower() == word[0].upper()
        or word.casefold() in {"de", "of", "the"}
        for word in words
    )


def _is_location_id(value: str) -> bool:
    unmarked = "".join(char for char in value if not unicode_category(char).startswith("M"))
    return _LOCATION_ID.fullmatch(unmarked) is not None


def _location_segment(segment: str, *, allow_unit: bool) -> bool:
    if _NON_LOCATION_WORDS.search(segment):
        return False
    place = _LOCATION_RELATION.sub("", segment)
    words = place.replace("#", " ").split()
    if not 1 <= len(words) <= 8:
        return False
    if allow_unit and len(words) > 1 and words[0].casefold().rstrip(".") in _UNIT_PREFIXES:
        index = 2 if words[1].casefold().rstrip(".") == "no" else 1
        if index < len(words) and _is_location_id(words[index]):
            return index + 1 == len(words) or _place_name(words[index + 1:])
    if allow_unit and _is_location_id(words[0]) and place == segment:
        if len(words) == 1:
            return not words[0].isdecimal()
        return _place_name(words[1:])
    return _place_name(words)


def _is_address_location(value: str, *, allow_unit: bool) -> bool:
    segments = [segment.strip() for segment in re.split(r"[,\n]", value)]
    if allow_unit and len(segments) > 1 and re.fullmatch(r"\d{1,5}", segments[0]):
        segments = segments[1:]
    return len(segments) <= 8 and all(
        _location_segment(segment, allow_unit=allow_unit) for segment in segments
    )


def _clean(value: str) -> str:
    return value.strip(" \t\r\n,.;")


def _normalize(field: _Field, value: str) -> str | None:
    value = _clean(_INTRO.sub("", _clean(value)))
    if not value or _UNCERTAIN.search(value):
        return None
    if field == "postal_code":
        return value if _PIN.fullmatch(value) else None
    if field == "user_phone":
        phone = re.sub(r"[()\s-]", "", value)
        return phone if _PHONE.fullmatch(phone) else None
    if field == "category":
        return _CATEGORIES.get(value.casefold())

    if _STANDALONE_NUMBER.search(value) or _GROUPED_PHONE.search(value) or value.casefold() in _CATEGORIES:
        return None
    length_limit = 200 if field in {"address_line", "address_line2"} else 120
    if len(value) > length_limit or not any(char.isalpha() for char in value):
        return None
    if field in {"address_line", "address_line2"} and not _is_address_location(
        value, allow_unit=field == "address_line",
    ):
        return None
    if field in {"city", "user_name"} and (
        _NON_LOCATION_WORDS.search(value) or len(value.split()) > 8
        or not all(c.isalpha() or unicode_category(c).startswith("M") or c in " .’-'" for c in value)
    ):
        return None
    return value


def _collect(field: _Field, value: str) -> dict[_Field, str | None]:
    if field == "address_line":
        return _collect_street(value)
    return {field: _normalize(field, value)}


def _collect_street(value: str) -> dict[_Field, str | None]:
    value = _clean(_INTRO.sub("", _clean(value)))
    if (callback := _CALLBACK_SUFFIX.fullmatch(value)) is not None and _normalize(
        "user_phone", callback["phone"],
    ) is not None:
        value = callback["line"]
    before_label, comma, last_segment = value.rpartition(",")
    category = _normalize("category", last_segment) if comma else None
    postal = _TRAILING_PIN.fullmatch(before_label if category else value)
    if postal is None:
        return {"address_line": _normalize("address_line", value)}
    street = _normalize("address_line", postal["line"])
    if street is None:
        return {"address_line": None}
    fields: dict[_Field, str | None] = {
        "address_line": street,
        "postal_code": postal["pin"],
    }
    if category is not None:
        fields["category"] = category
    return fields


class PrivateAddressDraft(BaseModel):
    """Temporary fields suitable for the caller's encrypted, expiring session."""

    model_config = ConfigDict(
        strict=True, extra="forbid", frozen=True, hide_input_in_errors=True, str_strip_whitespace=True,
    )

    address_line: str | None = Field(default=None, min_length=1, max_length=200, repr=False)
    address_line2: str | None = Field(default=None, min_length=1, max_length=200, repr=False)
    city: str | None = Field(default=None, min_length=1, max_length=120, repr=False)
    postal_code: str | None = Field(default=None, pattern=r"^[1-9][0-9]{5}$", repr=False)
    user_name: str | None = Field(default=None, min_length=1, max_length=120, repr=False)
    user_phone: str | None = Field(default=None, pattern=r"^\+?[1-9][0-9]{9,14}$", repr=False)
    category: Literal["HOME", "WORK", "OFFICE", "FRIENDS_AND_FAMILY", "OTHER"] | None = Field(
        default=None, repr=False,
    )

    @property
    def question(self) -> str | None:
        field = self._missing
        if field is not None:
            return _QUESTIONS[field]
        if self.address is None:
            return "The full address is too long for Swiggy. Can you shorten the street address?"
        return None

    @property
    def address(self) -> NewAddress | None:
        if self._missing is not None or self.address_line is None or self.city is None:
            return None
        street, comma, suffix = self.address_line.rpartition(",")
        line = street if comma and suffix.strip().casefold() == self.city.casefold() else self.address_line
        parts = [line, self.address_line2, f"{self.city} {self.postal_code}"]
        try:
            return NewAddress.model_validate({
                "full_address": ", ".join(part for part in parts if part is not None),
                "address_line": line,
                "address_line2": self.address_line2 or "",
                "city": self.city,
                "postal_code": self.postal_code,
                "user_name": self.user_name,
                "user_phone": self.user_phone,
                "category": self.category,
            })
        except ValidationError:
            return None

    @property
    def _missing(self) -> _Field | None:
        return next((field for field in _QUESTIONS if getattr(self, field) is None), None)

    def accept(self, message: str, *, allow_unlabeled: bool = True) -> "PrivateAddressDraft":
        """Accept named fields and, inside the flow, an answer to the current question."""
        message = message.strip()
        if _MIXED_OR_SECRET.search(message) or re.search(
            r"@|\b(?:payment|upi|find|search|buy)\b|\b(?:and|then)\s+(?:add|remove|change|show)\b",
            message, re.IGNORECASE,
        ):
            return self
        matches = list(_NAMED_FIELDS.finditer(message))
        updates: dict[_Field, str | None] = {}
        field = self._missing
        if field is None and self.address is None:
            field = "address_line"
        if allow_unlabeled and field is not None:
            leading_answer = message[:matches[0].start()] if matches else message
            updates.update({key: value for key, value in _collect(field, leading_answer).items() if value is not None})

        explicit_fields: set[_Field] = set()
        for index, match in enumerate(matches):
            end = matches[index + 1].start() if index + 1 < len(matches) else len(message)
            for named_field in _LABELS:
                if match[named_field] is None:
                    continue
                explicit_fields.add(named_field)
                for key, value in _collect(named_field, message[match.end():end]).items():
                    prior = updates.get(key, value)
                    updates[key] = value if prior == value else None

        # A changed PIN and a different street location may describe a new city.
        pin = updates.get("postal_code")
        if self.postal_code and pin and self.postal_code != pin:
            if "postal_code" not in explicit_fields:
                updates["postal_code"] = None
            if "city" not in explicit_fields and self.city is not None and (street := updates.get("address_line")):
                last_segment = street.rpartition(",")[2].strip()
                if last_segment.casefold() != self.city.casefold():
                    updates["city"] = None
        if not updates:
            return self
        return self.model_validate(self.model_dump() | updates)
