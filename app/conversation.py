"""Single-turn Groq interpretation boundary with strict Python validation."""

import json
import re
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from app.telegram_polling import NoRedirect

GROQ_URL = 'https://api.groq.com/openai/v1/chat/completions'
GROQ_MODEL = 'openai/gpt-oss-120b'
MAX_MESSAGE_CHARS = 200
MAX_RESPONSE_BYTES = 65536
REQUEST_TIMEOUT_SECONDS = 10

_ALLOWED_INTENTS = frozenset({
    'search',
    'cart_lookup',
    'cart_add',
    'cart_remove',
    'cart_clear',
    'clarify',
    'write_blocked',
    'not_yet_supported',
    'chat_help',
})

_EXPECTED_KEYS = frozenset({'intent', 'query', 'quantity', 'prompt'})
MAX_QUANTITY = 50

_EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')
_PHONE_RE = re.compile(
    r'(?<!\d)(?:(?:\+?91[\s.-]?)|0)?(?:\d{5}[\s.-]?\d{5}|\d{3}[\s.-]?\d{3}[\s.-]?\d{4}|\d{10})(?!\d)'
)

_RESPONSE_SCHEMA = {
    'type': 'json_schema',
    'json_schema': {
        'name': 'grocer_interpretation',
        'strict': True,
        'schema': {
            'type': 'object',
            'properties': {
                'intent': {
                    'type': 'string',
                    'enum': sorted(_ALLOWED_INTENTS),
                },
                'query': {'type': ['string', 'null']},
                'quantity': {'type': ['integer', 'null']},
                'prompt': {'type': ['string', 'null']},
            },
            'required': ['intent', 'query', 'quantity', 'prompt'],
            'additionalProperties': False,
        },
    },
}

_SYSTEM_PROMPT = (
    'You classify one grocery chat message for Swiggy Instamart. '
    'Never call tools, invent prices, or perform actions. '
    'Return only a JSON object matching the schema with keys intent, query, quantity, prompt.\n'
    '- "search": one clear product lookup. Includes questions about price, stock, pack size, or quantity '
    '(e.g. "how much is curd?", "is 1L Amul milk available?", "how many eggs in a pack?"), '
    'soft shopping statements (e.g. "I need milk", "can you get me bread?"), '
    'and common Indian/Hinglish grocery terms or minor typos normalized to clean English '
    '(e.g. doodh -> milk, dahi -> curd, atta -> atta, paneer -> paneer, amul taza -> Amul Taaza milk). '
    'Set query to the normalized product name, quantity to null, and prompt to null.\n'
    '- "cart_lookup": read request to view the current cart, items in the cart, or the bill/total '
    '(e.g. "what\'s in my cart?", "show my bill", "mera cart dikhao"). Set query, quantity, and prompt to null.\n'
    '- "cart_add": explicit request to add one item to the cart '
    '(e.g. "add milk", "add 2 Amul Taaza 1L", "add 2 more milk", "doodh cart me daalo"). '
    'Set query to the normalized product name, quantity to the integer count if stated or null if omitted, '
    'and prompt to null.\n'
    '- "cart_remove": explicit request to remove one item from the cart '
    '(e.g. "remove milk", "remove 1 milk", "delete bread", "doodh hatao"). '
    'Set query to the normalized item name, quantity to the integer count to remove if stated or null to remove all, '
    'and prompt to null.\n'
    '- "cart_clear": explicit request to clear or empty the entire cart '
    '(e.g. "clear my cart", "empty cart", "cart khaali karo"). Never treat bare "yes" as cart_clear. '
    'Set query, quantity, and prompt to null.\n'
    '- "clarify": vague shopping request (e.g. "something cold", "breakfast", "yes") '
    'or multi-item request (e.g. "milk and bread", "add milk and bread", "remove milk and bread" — ask which single item first). '
    'Set prompt to a short simple-English question, query to null, and quantity to null.\n'
    '- "write_blocked": explicit request to set exact cart quantity, buy, order, '
    'checkout, cancel, reorder, or change address/account data. Set query, quantity, and prompt to null.\n'
    '- "not_yet_supported": read request for order history, delivery tracking, or support. '
    'Set query, quantity, and prompt to null.\n'
    '- "chat_help": greeting, thanks, or asking what Grocer can do. Set query, quantity, and prompt to null.'
)


@dataclass(frozen=True)
class Interpretation:
    kind: str
    query: str | None = None
    prompt: str | None = None
    quantity: int | None = None


def contains_personal_contact(text):
    return bool(_EMAIL_RE.search(text) or _PHONE_RE.search(text))


def _clean_text(value):
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > MAX_MESSAGE_CHARS:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    return cleaned


def parse_interpretation(raw_content):
    if not isinstance(raw_content, str) or not raw_content.strip() or len(raw_content) > MAX_RESPONSE_BYTES:
        return Interpretation('provider_error')
    try:
        data = json.loads(raw_content)
    except ValueError:
        return Interpretation('provider_error')
    if not isinstance(data, dict) or set(data.keys()) != _EXPECTED_KEYS:
        return Interpretation('provider_error')
    intent = data.get('intent')
    query = data.get('query')
    quantity = data.get('quantity')
    prompt = data.get('prompt')
    if not isinstance(intent, str) or intent not in _ALLOWED_INTENTS:
        return Interpretation('provider_error')
    if quantity is not None and type(quantity) is not int:
        return Interpretation('provider_error')
    if intent == 'search':
        cleaned = _clean_text(query)
        if cleaned is None or cleaned.startswith('/') or prompt is not None or quantity is not None:
            return Interpretation('provider_error')
        return Interpretation('search', query=cleaned)
    if intent in ('cart_add', 'cart_remove'):
        cleaned = _clean_text(query)
        if cleaned is None or cleaned.startswith('/') or prompt is not None:
            return Interpretation('provider_error')
        if quantity is not None and not (1 <= quantity <= MAX_QUANTITY):
            return Interpretation('clarify', prompt=f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.')
        return Interpretation(intent, query=cleaned, quantity=quantity)
    if intent == 'clarify':
        cleaned = _clean_text(prompt)
        if cleaned is None or query is not None or quantity is not None:
            return Interpretation('provider_error')
        return Interpretation('clarify', prompt=cleaned)
    if query is not None or prompt is not None or quantity is not None:
        return Interpretation('provider_error')
    return Interpretation(intent)


class GroqInterpreter:
    def __init__(self, api_key, *, timeout=REQUEST_TIMEOUT_SECONDS):
        if (not isinstance(api_key, str) or not api_key.strip()
                or not api_key.isascii() or not api_key.isprintable()
                or api_key != api_key.strip()):
            raise ValueError('Invalid Groq API key')
        self._api_key = api_key
        self._timeout = timeout

    def interpret(self, text):
        if not isinstance(text, str):
            return Interpretation('clarify', prompt='Please send one short product question or name.')
        cleaned = text.strip()
        if not cleaned or len(cleaned) > MAX_MESSAGE_CHARS:
            return Interpretation('clarify', prompt='Please send one short product question or name.')
        if contains_personal_contact(cleaned):
            return Interpretation('privacy_blocked')
        payload = {
            'model': GROQ_MODEL,
            'temperature': 0,
            'reasoning_effort': 'low',
            'reasoning_format': 'hidden',
            'response_format': _RESPONSE_SCHEMA,
            'messages': [
                {'role': 'system', 'content': _SYSTEM_PROMPT},
                {'role': 'user', 'content': cleaned},
            ],
        }
        headers = {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + self._api_key,
            'User-Agent': 'grocer/1.0 (urllib)',
        }
        request = Request(
            GROQ_URL,
            data=json.dumps(payload).encode('utf-8'),
            headers=headers,
            method='POST',
        )
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=self._timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
        except (HTTPError, URLError, TimeoutError, OSError):
            return Interpretation('provider_error')
        if len(body) > MAX_RESPONSE_BYTES:
            return Interpretation('provider_error')
        try:
            envelope = json.loads(body)
            choices = envelope['choices']
            content = choices[0]['message']['content']
        except (ValueError, UnicodeError, KeyError, IndexError, TypeError):
            return Interpretation('provider_error')
        return parse_interpretation(content)
