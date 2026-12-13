"""Local routing and positive clearance for public shopping requests."""
import re
from dataclasses import dataclass

# Only public vocabulary can cross the model boundary. Unknown text stays local.
_PUBLIC = frozenset([
    "a", "an", "the", "my", "i", "me", "we", "us", "want", "like", "need", "looking", "for",
    "can", "could", "would", "you", "please", "see", "check", "if", "is", "are", "there", "any",
    "available", "availability", "have", "do", "does", "stock", "in", "some", "show", "find",
    "search", "get", "what", "whats", "how", "much", "cost", "price", "prices", "breakfast",
    "lunch", "dinner", "today", "now", "and", "also", "plus", "or", "more", "options", "other",
    "else", "alternatives", "another", "cart", "basket", "bill", "total", "items", "charges",
    "fees", "orders", "order", "history", "last", "recent", "time", "did", "delivery", "where",
    "status", "tracking", "track", "saved", "addresses", "add", "remove", "make", "change", "set",
    "to", "two", "three", "one", "four", "five", "six", "only", "when", "clear", "empty", "it",
    "that", "this", "milk", "eggs", "egg", "bread", "rice", "oats", "butter", "cheese", "curd",
    "yogurt", "paneer", "ghee", "oil", "wheat", "flour", "atta", "sugar", "salt", "tea", "coffee",
    "biscuits", "chocolate", "apples", "apple", "bananas", "banana", "tomato", "tomatoes",
    "onion", "onions", "potato", "potatoes", "fruit", "fruits", "vegetables", "coriander",
    "broccoli", "spinach", "cucumber", "lemon", "garlic", "ginger", "dragonfruit", "water",
    "juice", "orange", "mango", "carrots", "dal", "pulses", "beans", "nuts", "chicken", "fish",
    "soap", "detergent", "shampoo", "amul", "farm", "dairy", "fresh", "whole", "skimmed", "toned",
    "full", "cream", "brown", "white", "basmati", "organic", "pack", "packets", "packet",
    "bottle", "kg", "g", "l", "ml", "pcs", "pieces",
])


def public_text(text: str) -> bool:
    if not 0 < len(text) <= 240 or not re.fullmatch(r"[A-Za-z0-9 ?.!,]+", text):
        return False
    tokens = re.findall(r"[a-z]+|[0-9]+", text.lower())
    return bool(tokens) and all(
        token in _PUBLIC or (
            token.isdigit() and len(token) <= 3 and i + 1 < len(tokens)
            and tokens[i + 1] in {"kg", "g", "ml", "l", "pcs", "pieces"}
        ) for i, token in enumerate(tokens)
    )


ADD_ADDRESS = re.compile(
    r"(?:(?:i(?:'d|’d| would) like to|i want to|can you|please|can i) )?"
    r"(?:add|save) (?:my |a |an )?(?:new )?(?:delivery )?address[?.!]?"
)
USE_ADDRESS = re.compile(
    r"(?:please )?(?:use |deliver to |switch to |make )?(?:my )?(home|office|work|other|(?<=use )[a-z ]{1,60}?|(?<=deliver to )[a-z ]{1,60}?|(?<=switch to )[a-z ]{1,60}?)"
    r"(?: (today|for this shop|as default|as my default|my default))?[?.!]?"
)


_QUANTITIES = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_EDIT = re.compile(
    r"(?:please )?(?:(?:make|set|change) (?:the )?([a-z][a-z0-9 ().-]{0,119}?) (?:to )?"
    r"(one|two|three|four|five|six|[1-9][0-9]?)|remove (?:the )?([a-z][a-z0-9 ().-]{0,119}?)(?: from my cart)?)"
    r"(?: and find (?:some )?([a-z ]{1,60}))?[.!]?"
)


@dataclass(frozen=True)
class NamedEdit:
    name: str
    quantity: int | None
    search: str | None
    others: tuple["NamedEdit", ...] = ()


def _single_edit(command: str) -> NamedEdit | None:
    match = _EDIT.fullmatch(command)
    if not match or re.search(r"\b(if|unless|provided|only|or|when|except)\b", command):
        return None
    name = match[1] or match[3]
    if " and " in name or (not public_text(name) and "(" not in name):
        return None
    amount = match[2]
    quantity = int(amount) if amount and amount.isdigit() else _QUANTITIES.get(amount)
    return NamedEdit(name, quantity, match[4])


def named_edit(command: str) -> NamedEdit | None:
    """Combine independent changes to distinct rows in one cart replacement."""
    command = re.sub(r"^(?:can|could|would) you (?:please )?", "", command)
    command = command.rstrip("?.!").removesuffix(" please")
    if len(command) > 360 or re.search(r"\b(if|unless|provided|only|or|when|except|then|after|before)\b", command):
        return None
    parts = re.split(r"(?:,? and |, )(?=(?:please )?(?:make|change|set|remove) )", command)
    if len(parts) > 4:
        return None
    edits = []
    for part in parts:
        edit = _single_edit(part)
        if not edit or (edit.search and not public_text(edit.search)):
            return None
        edits.append(edit)
    if sum(bool(edit.search) for edit in edits) > 1:
        return None
    first = edits[0]
    return NamedEdit(first.name, first.quantity, next((e.search for e in edits if e.search), None), tuple(edits[1:]))
