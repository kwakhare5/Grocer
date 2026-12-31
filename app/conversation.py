"""Single-turn Groq interpretation boundary with strict Python validation."""

import json
import re
import time
from dataclasses import dataclass
from urllib.error import HTTPError, URLError

from app.http_pool import HTTPS_POOL, ResponseTooLargeError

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
    'address_list',
    'order_history',
    'order_track',
    'reorder_preview',
    'support_handoff',
    'checkout_request',
    'clarify',
    'write_blocked',
    'not_yet_supported',
    'chat_help',
})

_EXPECTED_KEYS = frozenset({'intent', 'query', 'quantity', 'prompt', 'items'})
MAX_QUANTITY = 50
MAX_MULTI_ITEMS = 3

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
                'items': {
                    'anyOf': [
                        {
                            'type': 'array',
                            'items': {
                                'type': 'object',
                                'properties': {
                                    'query': {'type': 'string'},
                                    'quantity': {'type': ['integer', 'null']},
                                },
                                'required': ['query', 'quantity'],
                                'additionalProperties': False,
                            },
                        },
                        {'type': 'null'},
                    ],
                },
            },
            'required': ['intent', 'query', 'quantity', 'prompt', 'items'],
            'additionalProperties': False,
        },
    },
}

_SYSTEM_PROMPT = (
    'You classify one grocery chat message for Swiggy Instamart. '
    'Never call tools, invent prices, or perform actions. '
    'Return only a JSON object matching the schema with keys intent, query, quantity, prompt, items.\n'
    '- "search": one clear product lookup. Includes questions about price, stock, pack size, or quantity '
    '(e.g. "how much is curd?", "is 1L Amul milk available?", "how many eggs in a pack?"), '
    'soft shopping statements (e.g. "I need milk", "can you get me bread?"), '
    'and common Indian/Hinglish grocery terms or minor typos normalized to clean English '
    '(e.g. doodh -> milk, dahi -> curd, atta -> atta, paneer -> paneer, amul taza -> Amul Taaza milk). '
    'Treat any bare or misspelled grocery word as "search", never "not_yet_supported". '
    'Set query to the normalized product name, and quantity, prompt, items to null.\n'
    '- "cart_lookup": read request to view the current cart, items in the cart, or the bill/total '
    '(e.g. "what\'s in my cart?", "show my bill", "mera cart dikhao"). Set query, quantity, prompt, items to null.\n'
    '- "cart_add": explicit request with an add verb (e.g. "add", "put", "daalo") to add 1 to 3 items to the cart. '
    'Never treat bare product names without an add verb (e.g. "milk and bread") as cart_add. '
    'For one item (e.g. "add milk", "add 2 Amul Taaza 1L", "doodh cart me daalo"): '
    'set query to the normalized product name, quantity to the integer count or null, prompt to null, items to null. '
    'Never infer quantity from pack sizes, counts inside a pack name, or titles '
    '(e.g. "500ml", "1L", "pack of 4", "6-count tray", "box of 12") — '
    'leave quantity as null unless the user explicitly asks to add multiple separate packs or units (e.g. "add 2 milk", "add 3 packs of eggs"). '
    'For 2 or 3 items (e.g. "add milk and bread", "add 2 milk and 1 brown bread"): '
    'set query, quantity, prompt to null, and items to a list of {query, quantity} objects.\n'
    '- "cart_remove": explicit request to remove 1 to 3 items from the cart. '
    'For one item (e.g. "remove milk", "remove 1 milk", "doodh hatao"): '
    'set query to the normalized item name, quantity to the integer count or null to remove all, prompt to null, items to null. '
    'For 2 or 3 items (e.g. "remove milk and bread", "remove 1 milk and eggs"): '
    'set query, quantity, prompt to null, and items to a list of {query, quantity} objects.\n'
    '- "cart_clear": explicit request to clear or empty the entire cart '
    '(e.g. "clear my cart", "empty cart", "cart khaali karo"). Never treat bare "yes" as cart_clear. '
    'Set query, quantity, prompt, items to null.\n'
    '- "address_list": read request to view or switch saved delivery addresses '
    '(e.g. "show my addresses", "change delivery address", "deliver to another address", "mere addresses dikhao"). '
    'Set query, quantity, prompt, items to null.\n'
    '- "order_history": read request to view recent past orders '
    '(e.g. "show my orders", "what was my last order?", "past orders", "mere orders dikhao"). '
    'Set query, quantity, prompt, items to null.\n'
    '- "order_track": read request to track an active delivery or order status '
    '(e.g. "track my order", "where is my delivery?", "mera order kaha hai"). '
    'Set query, quantity, prompt, items to null.\n'
    '- "reorder_preview": request to reorder items from a past order '
    '(e.g. "reorder my last order", "order the same items again", "pichhla order repeat karo"). '
    'Set query, quantity, prompt, items to null.\n'
    '- "support_handoff": request for refunds, order cancellation, missing/damaged items, or customer support '
    '(e.g. "I want a refund", "cancel my order", "item missing from my order", "help with my last delivery"). '
    'Set query, quantity, prompt, items to null.\n'
    '- "checkout_request": clear single request to check out or place an order for the current cart '
    '(e.g. "checkout", "place my order", "order my cart", "buy my cart", "mera order place karo"). '
    'Never treat bare "yes", "ok", "confirm", mixed requests (e.g. "add milk and checkout"), '
    'or budget-override requests (e.g. "buy it anyway", "override limit") as checkout_request. '
    'Set query, quantity, prompt, items to null.\n'
    '- "clarify": vague shopping request (e.g. "something cold", "breakfast", "yes"), '
    'bare multi-item phrase without an add/remove verb (e.g. "milk and bread"), '
    'invalid zero or negative quantity (e.g. "add 0 milk"), '
    '4 or more items to add/remove (ask to split into up to 3 items at a time), '
    'or mixed cart actions without checkout (e.g. "add milk and remove bread" — ask which single action first). '
    'Set prompt to a short simple-English question, and query, quantity, items to null.\n'
    '- "write_blocked": explicit request to set exact cart quantity, override the spending limit, '
    'share payment card/CVV/OTP/PIN details, combine cart changes with checkout '
    '(e.g. "remove butter from cart and checkout", "add milk and checkout"), '
    'or change/create/delete address or account data. '
    'Set query, quantity, prompt, items to null.\n'
    '- "not_yet_supported": read request for other unsupported features not listed above. '
    'Set query, quantity, prompt, items to null.\n'
    '- "chat_help": greeting, thanks, or asking what Grocer can do. Set query, quantity, prompt, items to null.'
)


@dataclass(frozen=True)
class Interpretation:
    kind: str
    query: str | None = None
    prompt: str | None = None
    quantity: int | None = None
    items: tuple[tuple[str, int | None], ...] | None = None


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


def _parse_cart_items(intent, raw_items):
    if not isinstance(raw_items, list) or not raw_items:
        return Interpretation('provider_error')
    if len(raw_items) > MAX_MULTI_ITEMS:
        return Interpretation('clarify', prompt=f'Please send up to {MAX_MULTI_ITEMS} items at a time.')
    parsed = []
    for entry in raw_items:
        if not isinstance(entry, dict) or set(entry.keys()) != {'query', 'quantity'}:
            return Interpretation('provider_error')
        cleaned = _clean_text(entry.get('query'))
        qty = entry.get('quantity')
        if cleaned is None or cleaned.startswith('/'):
            return Interpretation('provider_error')
        if qty is not None and type(qty) is not int:
            return Interpretation('provider_error')
        if qty is not None and not (1 <= qty <= MAX_QUANTITY):
            return Interpretation('clarify', prompt=f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.')
        parsed.append((cleaned, qty))
    if len(parsed) == 1:
        return Interpretation(intent, query=parsed[0][0], quantity=parsed[0][1])
    return Interpretation(intent, items=tuple(parsed))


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
    items = data.get('items')
    if not isinstance(intent, str) or intent not in _ALLOWED_INTENTS:
        return Interpretation('provider_error')
    if quantity is not None and type(quantity) is not int:
        return Interpretation('provider_error')
    if intent == 'search':
        cleaned = _clean_text(query)
        if cleaned is None or cleaned.startswith('/') or prompt is not None or quantity is not None or items is not None:
            return Interpretation('provider_error')
        return Interpretation('search', query=cleaned)
    if intent in ('cart_add', 'cart_remove'):
        if items is not None:
            if query is not None or quantity is not None or prompt is not None:
                return Interpretation('provider_error')
            return _parse_cart_items(intent, items)
        cleaned = _clean_text(query)
        if cleaned is None or cleaned.startswith('/') or prompt is not None:
            return Interpretation('provider_error')
        if quantity is not None and not (1 <= quantity <= MAX_QUANTITY):
            return Interpretation('clarify', prompt=f'Please choose a whole quantity between 1 and {MAX_QUANTITY}.')
        return Interpretation(intent, query=cleaned, quantity=quantity)
    if intent == 'clarify':
        cleaned = _clean_text(prompt)
        if cleaned is None or query is not None or quantity is not None or items is not None:
            return Interpretation('provider_error')
        return Interpretation('clarify', prompt=cleaned)
    if query is not None or prompt is not None or quantity is not None or items is not None:
        return Interpretation('provider_error')
    return Interpretation(intent)


_COMMAND_INTENTS = {
    '/cart': 'cart_lookup',
    '/orders': 'order_history',
    '/addresses': 'address_list',
    '/help': 'chat_help',
    '/clear': 'cart_clear',
    '/checkout': 'checkout_request',
    '/start': 'chat_help',
}

_SHORTCUT_INTENTS = {
    'hi': 'chat_help',
    'hello': 'chat_help',
    'hey': 'chat_help',
    'help': 'chat_help',
    'menu': 'chat_help',
    'start': 'chat_help',
    'what can you do': 'chat_help',
    'hi what can you do': 'chat_help',
    'thanks': 'chat_help',
    'thank you': 'chat_help',
    'checkout': 'checkout_request',
    'place my order': 'checkout_request',
    'order my cart': 'checkout_request',
    'buy my cart': 'checkout_request',
    'review checkout': 'checkout_request',
    'cart': 'cart_lookup',
    'my cart': 'cart_lookup',
    'show cart': 'cart_lookup',
    'show my cart': 'cart_lookup',
    'view cart': 'cart_lookup',
    'bill': 'cart_lookup',
    'my bill': 'cart_lookup',
    'show bill': 'cart_lookup',
    'show my bill': 'cart_lookup',
    'mera cart': 'cart_lookup',
    'mera cart dikhao': 'cart_lookup',
    'cart dikhao': 'cart_lookup',
    'show my cart and bill': 'cart_lookup',
    'whats in my cart': 'cart_lookup',
    "what's in my cart": 'cart_lookup',
    'mera bill': 'cart_lookup',
    'mera bill dikhao': 'cart_lookup',
    'clear cart': 'cart_clear',
    'clear my cart': 'cart_clear',
    'empty cart': 'cart_clear',
    'empty my cart': 'cart_clear',
    'cart khaali karo': 'cart_clear',
    'cart khali karo': 'cart_clear',
    'orders': 'order_history',
    'my orders': 'order_history',
    'show orders': 'order_history',
    'show my orders': 'order_history',
    'last order': 'order_history',
    'past orders': 'order_history',
    'mere orders': 'order_history',
    'mere orders dikhao': 'order_history',
    'orders dikhao': 'order_history',
    'order history': 'order_history',
    'recent orders': 'order_history',
    'addresses': 'address_list',
    'my addresses': 'address_list',
    'show addresses': 'address_list',
    'show my addresses': 'address_list',
    'address': 'address_list',
    'change address': 'address_list',
    'switch address': 'address_list',
    'mere addresses': 'address_list',
    'mere addresses dikhao': 'address_list',
    'addresses dikhao': 'address_list',
    'saved addresses': 'address_list',
    'track': 'order_track',
    'track order': 'order_track',
    'track my order': 'order_track',
    'delivery status': 'order_track',
    'mera order kaha hai': 'order_track',
    'mera order kahan hai': 'order_track',
    'where is my order': 'order_track',
    'where is my delivery': 'order_track',
    'reorder': 'reorder_preview',
    'reorder my last order': 'reorder_preview',
    'repeat last order': 'reorder_preview',
    'repeat my last order': 'reorder_preview',
}


def match_shortcut(text):
    cleaned = re.sub(r'\s+', ' ', text.strip().lower())
    cmd_intent = _COMMAND_INTENTS.get(cleaned)
    if cmd_intent is not None:
        return Interpretation(cmd_intent)
    normalized = cleaned.rstrip('?!.').strip()
    intent = _SHORTCUT_INTENTS.get(normalized)
    return None if intent is None else Interpretation(intent)


class GroqInterpreter:
    def __init__(self, api_key, *, timeout=REQUEST_TIMEOUT_SECONDS, max_tokens=None):
        if (not isinstance(api_key, str) or not api_key.strip()
                or not api_key.isascii() or not api_key.isprintable()
                or api_key != api_key.strip()):
            raise ValueError('Invalid Groq API key')
        if max_tokens is not None and (type(max_tokens) is not int or max_tokens <= 0):
            raise ValueError('max_tokens must be a positive integer')
        self._api_key = api_key
        self._timeout = timeout
        self._max_tokens = max_tokens
        self.last_error_code = None

    def interpret(self, text):
        self.last_error_code = None
        if not isinstance(text, str):
            return Interpretation('clarify', prompt='Please send one short product question or name.')
        cleaned = text.strip()
        if not cleaned or len(cleaned) > MAX_MESSAGE_CHARS:
            return Interpretation('clarify', prompt='Please send one short product question or name.')
        if contains_personal_contact(cleaned):
            return Interpretation('privacy_blocked')
        shortcut = match_shortcut(cleaned)
        if shortcut is not None:
            return shortcut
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
        if self._max_tokens is not None:
            payload['max_tokens'] = self._max_tokens
        headers = {
            'Content-Type': 'application/json',
            'Authorization': 'Bearer ' + self._api_key,
            'User-Agent': 'grocer/1.0 (urllib)',
        }
        t0 = time.perf_counter()
        try:
            response = HTTPS_POOL.request(
                GROQ_URL,
                method='POST',
                body=json.dumps(payload).encode('utf-8'),
                headers=headers,
                timeout=self._timeout,
                max_bytes=MAX_RESPONSE_BYTES,
                idempotent=True,
            )
            body = response.read(MAX_RESPONSE_BYTES + 1)
        except (HTTPError, URLError, TimeoutError, OSError, ResponseTooLargeError) as exc:
            if isinstance(exc, HTTPError):
                self.last_error_code = exc.code
            err = str(exc.code) if isinstance(exc, HTTPError) else type(exc).__name__
            print(f'event=timing stage=groq ok=False intent=provider_error err={err} ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            return Interpretation('provider_error')
        if len(body) > MAX_RESPONSE_BYTES:
            print(f'event=timing stage=groq ok=False intent=provider_error ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            return Interpretation('provider_error')
        try:
            envelope = json.loads(body)
            choices = envelope['choices']
            content = choices[0]['message']['content']
        except (ValueError, UnicodeError, KeyError, IndexError, TypeError):
            print(f'event=timing stage=groq ok=False intent=provider_error ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            return Interpretation('provider_error')
        parsed = parse_interpretation(content)
        ok = parsed.kind != 'provider_error'
        print(f'event=timing stage=groq ok={ok} intent={parsed.kind} ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
        return parsed
