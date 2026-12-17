"""Screen shopping text locally before any external interpretation."""

from __future__ import annotations

import logging
import re
from enum import Enum
from functools import lru_cache
from typing import TYPE_CHECKING
from unicodedata import category, name

from grocer_backend.shared_shopping import SHOPPING_MESSAGE_LIMIT

if TYPE_CHECKING:
    from spacy.language import Language
    from spacy.tokens import Doc

_LOGGER = logging.getLogger(__name__)
_PRIVATE_ENTITIES = frozenset({"PERSON", "GPE", "LOC", "FAC"})
_PLACE_RELATIONS = frozenset({"above", "across", "at", "behind", "below", "beside", "by", "in", "near", "on", "outside", "under"})
_PUBLIC_SHOPPING_REFERENCES = frozenset({"basket", "cart", "stock"})
_CLASSIFICATION_NOUNS = frozenset({"brands", "kinds", "sizes", "types", "varieties"})
_AMOUNT_VERBS = frozenset({"cost", "costing", "costs", "paid", "pay", "paying", "pays", "spend", "spending", "spends", "spent"})
_PRIVATE_FORMS = re.compile(
    r"@|https?://|(?:\d[ .()+-]*){4,}"
    r"|\b(?:otp|passcode|password|cvv|api[ _-]?key|access token|refresh token|"
    r"account number|card number|order number|tracking number|street address|address|pincode|"
    r"postal code|phone number|mobile number|my name|verification code)\b"
    r"|\b(?:my|our)\s+(?:apartment|building|city|flat|house|location|street)\b"
    r"|\b(?:flat|apartment|apt\.?|house|unit|door|building|plot)\s*(?:no\.?|number|#)?\s*[0-9]"
    r"|\b[0-9]{1,3}[a-z]?\s+(?:[\w'-]+\s+){0,4}(?:street|road|lane|avenue|drive|marg|nagar)\b",
    re.IGNORECASE,
)


@lru_cache(maxsize=1)
def _local_privacy_model() -> Language | None:
    try:
        import en_core_web_sm

        return en_core_web_sm.load(enable=["tok2vec", "tagger", "parser", "attribute_ruler", "ner"])
    except (ImportError, OSError, ValueError):
        _LOGGER.error("Local shopping privacy model is unavailable.")
        return None


def _possible_private_place(document: Doc) -> bool:
    # Named and compound objects of locative phrases can identify a place even
    # when the entity recognizer labels them as an organization or misses them.
    for token in document:
        if token.dep_ != "pobj" or token.lower_ in _PUBLIC_SHOPPING_REFERENCES or token.ent_type_ in {"DATE", "TIME"}:
            continue
        preposition = token.head.lower_
        governor = token.head.head
        if token.is_lower and not token.ent_type_ and not token.n_lefts and not token.n_rights:
            # These grammatical uses do not locate a shopper. A lone product
            # name in a classification phrase can be mistagged as a proper noun.
            if preposition == "on" and token.text == "offer":
                continue
            if preposition == "in" and token.text == "total" and governor.lower_ in _AMOUNT_VERBS:
                continue
            if preposition == "of" and governor.lower_ in _CLASSIFICATION_NOUNS:
                continue
        if token.pos_ == "PROPN":
            return True
        if preposition == "in" and token.text in {"pack", "packs"} and not token.ent_type_ and any(
            child.dep_ == "nummod" for child in token.children
        ):
            # The parser can attach a counted pack phrase to the particle “in”.
            # Its contents still go through the normal place and entity checks.
            continue
        spatial = preposition in _PLACE_RELATIONS or governor.lower_ == "next"
        qualified = any(child.dep_ in {"amod", "compound", "poss"} for child in token.children)
        bare_singular = token.tag_ == "NN" and not any(child.dep_ == "det" for child in token.children)
        recipient = preposition == "for" and (
            governor.pos_ == "NOUN" or any(child.dep_ == "dobj" for child in governor.children)
        )
        if recipient and token.text == "everything" and not token.ent_type_ and not qualified:
            # An indefinite pronoun can be mistagged as a bare noun, but is not a name.
            continue
        if (spatial or recipient) and (qualified or bare_singular):
            return True
    return False


def _possible_private_entity(document: Doc, model: Language) -> bool:
    for entity in document.ents:
        if entity.label_ not in _PRIVATE_ENTITIES:
            continue
        if entity.label_ == "PERSON" and len(entity) == 1:
            product = entity.root
            head = product.head
            packs = head.head
            if (
                product.is_lower and product.is_alpha and product.tag_ == "NN"
                and product.dep_ == "pobj" and not product.n_lefts and not product.n_rights
                and head.lower_ == "of" and head.dep_ == "prep" and product.i == head.i + 1
                and packs.lower_ in {"pack", "packs"} and packs.pos_ == "NOUN"
                and any(child.dep_ == "nummod" and child.pos_ == "NUM" for child in packs.children)
            ):
                # A common noun in a counted quantity is the pack's contents,
                # not a standalone name, recipient, place, or possessor.
                continue
            if entity.root.dep_ == "compound" and head.pos_ == "NOUN" and head.dep_ in {"dobj", "conj", "pobj"}:
                # A brand can be tagged as a person inside a product phrase.
                # A recipient or possessive has a different grammatical role.
                continue
        if entity.label_ == "PERSON" and entity.start == 0 and entity.end == 1:
            # Capitalization can make a sentence-initial imperative look like a
            # name. Recheck the grammatical role without forwarding that rewrite.
            alternate = model(document.text.lower())[0]
            if alternate.tag_ == "VB" and any(child.dep_ == "dobj" for child in alternate.children):
                continue
        return True
    return False


class ShoppingIssue(Enum):
    PRIVATE = "Leave out personal details and send just the shopping request."
    TOO_LONG = "Try a shorter message so I can check your request."
    UNCLEAR = "Which part should I check first?"
    UNAVAILABLE = "I couldn’t check that right now. Please try again in a moment."

    @property
    def reply(self) -> str:
        return self.value


def project_shopping_text(text: str) -> str | ShoppingIssue:
    """Keep a possibly private turn local without rewriting its meaning."""
    projected = text.strip()
    if len(projected) > SHOPPING_MESSAGE_LIMIT:
        return ShoppingIssue.TOO_LONG
    if _PRIVATE_FORMS.search(projected):
        return ShoppingIssue.PRIVATE
    if not (
        any(char.isalpha() for char in projected)
        and all(not char.isalpha() or name(char, "").startswith("LATIN") for char in projected)
        and all(not category(char).startswith("C") or char in "\n\r\t" for char in projected)
    ):
        return ShoppingIssue.UNCLEAR
    model = _local_privacy_model()
    if model is None:
        return ShoppingIssue.UNAVAILABLE
    document = model(projected)
    if _possible_private_place(document) or _possible_private_entity(document, model):
        return ShoppingIssue.PRIVATE
    return projected


def has_unresolved_clause_scope(text: str) -> bool:
    """Flag a syntactic modifier for a second interpretation before dispatch."""
    model = _local_privacy_model()
    if model is None:
        return True
    return any(token.dep_ == "mark" and token.head.dep_ != "ccomp" for token in model(text))


def compact_read_clause_count(text: str) -> int:
    """Count obvious separate requests, without treating product lists as full clauses."""
    model = _local_privacy_model()
    if model is None:
        return 0
    return sum(
        1 + sum(token.dep_ == "conj" and token.pos_ == "VERB" for token in sentence)
        for sentence in model(text).sents if any(token.is_alpha for token in sentence)
    )


def has_ambiguous_demonstrative_subject(text: str) -> bool:
    """Identify an ungrounded demonstrative used as the subject of a question."""
    model = _local_privacy_model()
    if model is None:
        return True
    document = model(text)
    return "?" in text and any(
        token.pos_ == "PRON" and token.dep_ in {"nsubj", "nsubjpass"}
        and "Dem" in token.morph.get("PronType")
        for token in document
    )
