import io
import json
from urllib.error import HTTPError, URLError

import pytest

from app.conversation import (
    GROQ_MODEL,
    GROQ_URL,
    MAX_RESPONSE_BYTES,
    GroqInterpreter,
    Interpretation,
    contains_personal_contact,
    parse_interpretation,
)


def _groq_response(content_obj):
    raw = json.dumps({
        'choices': [{'message': {'content': json.dumps(content_obj)}}],
    }).encode('utf-8')
    return io.BytesIO(raw)


def test_invalid_api_key_rejected():
    for bad in ('', '   ', 'gsk_bad\n', 'gsk_with space ', None):
        with pytest.raises(ValueError):
            GroqInterpreter(bad)


@pytest.mark.parametrize('text', [
    '9876543210',
    'call 98765 43210 for milk',
    '+91 98765-43210 milk',
    'send to 09876543210',
    '987-654-3210',
    'email me at shop.user@example.com',
])
def test_privacy_blocks_phone_and_email_without_http(monkeypatch, text):
    called = []

    def fail_open(_self, _request, timeout):
        called.append(timeout)
        raise AssertionError('Groq must not be called for personal contact info')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fail_open)
    assert contains_personal_contact(text) is True
    assert GroqInterpreter('gsk_synthetic').interpret(text) == Interpretation('privacy_blocked')
    assert called == []


@pytest.mark.parametrize('text', [
    'Amul Taaza 1000ml',
    '500g dahi',
    'how many eggs in a pack?',
    '2 packs of 1L milk',
])
def test_grocery_quantities_not_blocked_as_phone(text):
    assert contains_personal_contact(text) is False


@pytest.mark.parametrize('user_text,model_payload,expected', [
    (
        'how much is 1L Amul milk?',
        {'intent': 'search', 'query': 'Amul milk 1L', 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('search', query='Amul milk 1L'),
    ),
    (
        'doodh chahiye',
        {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('search', query='milk'),
    ),
    (
        'milk and bread',
        {'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': 'Which item should I check first: milk or bread?', 'items': None},
        Interpretation('clarify', prompt='Which item should I check first: milk or bread?'),
    ),
    (
        'add 2 milk to cart',
        {'intent': 'cart_add', 'query': 'milk', 'quantity': 2, 'prompt': None, 'items': None},
        Interpretation('cart_add', query='milk', quantity=2),
    ),
    (
        'add milk to cart',
        {'intent': 'cart_add', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('cart_add', query='milk', quantity=None),
    ),
    (
        'add 0 milk to cart',
        {'intent': 'cart_add', 'query': 'milk', 'quantity': 0, 'prompt': None, 'items': None},
        Interpretation('clarify', prompt='Please choose a whole quantity between 1 and 50.'),
    ),
    (
        'add 99 milk to cart',
        {'intent': 'cart_add', 'query': 'milk', 'quantity': 99, 'prompt': None, 'items': None},
        Interpretation('clarify', prompt='Please choose a whole quantity between 1 and 50.'),
    ),
    (
        'please empty everything in my cart',
        {'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('cart_clear'),
    ),
    (
        'override limit and order now',
        {'intent': 'write_blocked', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('write_blocked'),
    ),
    (
        'what is in my cart?',
        {'intent': 'cart_lookup', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('cart_lookup'),
    ),
    (
        'track my order please',
        {'intent': 'not_yet_supported', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('not_yet_supported'),
    ),
    (
        'hi there',
        {'intent': 'chat_help', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        Interpretation('chat_help'),
    ),
])
def test_valid_interpretations_and_request_contract(monkeypatch, user_text, model_payload, expected):
    captured = {}

    def synthetic_open(_self, request, timeout):
        captured['url'] = request.full_url
        captured['timeout'] = timeout
        captured['headers'] = dict(request.header_items())
        captured['payload'] = json.loads(request.data.decode('utf-8'))
        return _groq_response(model_payload)

    monkeypatch.setattr('urllib.request.OpenerDirector.open', synthetic_open)
    result = GroqInterpreter('gsk_synthetic').interpret(user_text)
    assert result == expected
    assert captured['url'] == GROQ_URL
    assert captured['timeout'] == 10
    assert captured['payload']['model'] == GROQ_MODEL
    assert captured['payload']['temperature'] == 0
    assert captured['payload']['reasoning_effort'] == 'low'
    assert captured['payload']['reasoning_format'] == 'hidden'
    assert captured['payload']['response_format']['type'] == 'json_schema'
    assert captured['headers']['User-agent'] == 'grocer/1.0 (urllib)'
    assert [m['role'] for m in captured['payload']['messages']] == ['system', 'user']
    assert captured['payload']['messages'][1]['content'] == user_text


@pytest.mark.parametrize('raw', [
    '',
    'not json',
    '[]',
    json.dumps({'intent': 'add_to_cart', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'tool': 'add_to_cart'}),
    json.dumps({'intent': 'search', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': '', 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': '/disconnect', 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': 'milk\nnow', 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': 'a' * 201, 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': 'extra', 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': 'milk', 'quantity': 1.5, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': 'milk', 'quantity': True, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': 'milk', 'quantity': '2', 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': '', 'quantity': 1, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': '/disconnect', 'quantity': 1, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': 'extra', 'items': None}),
    json.dumps({'intent': 'clarify', 'query': 'milk', 'quantity': None, 'prompt': 'Which one?', 'items': None}),
    json.dumps({'intent': 'clarify', 'query': None, 'quantity': 1, 'prompt': 'Which one?', 'items': None}),
    json.dumps({'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': '', 'items': None}),
    json.dumps({'intent': 'write_blocked', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_lookup', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_lookup', 'query': None, 'quantity': 1, 'prompt': None, 'items': None}),
    json.dumps({'intent': 'cart_lookup', 'query': None, 'quantity': None, 'prompt': 'checking', 'items': None}),
    json.dumps({'intent': 'not_yet_supported', 'query': None, 'quantity': None, 'prompt': 'oops', 'items': None}),
    json.dumps({'intent': 'search', 'query': 'milk', 'prompt': None, 'items': None}),
    json.dumps({'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': [{'query': 'milk', 'quantity': 1}]}),
    json.dumps({'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': [{'query': 'bread', 'quantity': 1}]}),
    json.dumps({'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None, 'items': []}),
    json.dumps({'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None, 'items': [{'query': 'milk', 'quantity': 1.5}]}),
    json.dumps({'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None, 'items': [{'query': '/disconnect', 'quantity': 1}]}),
    json.dumps({'intent': 'cart_add', 'query': None, 'quantity': None, 'prompt': None, 'items': [{'query': 'milk'}]}),
    json.dumps({'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': [{'query': 'milk', 'quantity': 1}]}),
])
def test_invalid_model_outputs_fail_safely(raw):
    assert parse_interpretation(raw) == Interpretation('provider_error')


def test_multi_item_interpretation_validates_cap_and_quantities():
    two = parse_interpretation(json.dumps({
        'intent': 'cart_add',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': [{'query': 'milk', 'quantity': 2}, {'query': 'bread', 'quantity': None}],
    }))
    assert two == Interpretation('cart_add', items=(('milk', 2), ('bread', None)))

    single = parse_interpretation(json.dumps({
        'intent': 'cart_add',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': [{'query': 'milk', 'quantity': 1}],
    }))
    assert single == Interpretation('cart_add', query='milk', quantity=1)

    four = parse_interpretation(json.dumps({
        'intent': 'cart_add',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': [
            {'query': 'milk', 'quantity': 1},
            {'query': 'bread', 'quantity': 1},
            {'query': 'eggs', 'quantity': 1},
            {'query': 'curd', 'quantity': 1},
        ],
    }))
    assert four == Interpretation('clarify', prompt='Please send up to 3 items at a time.')

    bad_qty = parse_interpretation(json.dumps({
        'intent': 'cart_add',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': [{'query': 'milk', 'quantity': 0}, {'query': 'bread', 'quantity': 1}],
    }))
    assert bad_qty == Interpretation('clarify', prompt='Please choose a whole quantity between 1 and 50.')


@pytest.mark.parametrize('exc', [
    HTTPError(GROQ_URL, 429, 'rate limited', {}, None),
    HTTPError(GROQ_URL, 500, 'server error', {}, None),
    URLError('network down'),
    TimeoutError('timed out'),
])
def test_provider_errors_return_distinct_outcome(monkeypatch, exc):
    def fail_open(_self, _request, timeout):
        raise exc

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fail_open)
    assert GroqInterpreter('gsk_synthetic').interpret('milk') == Interpretation('provider_error')


def test_oversized_or_malformed_http_body_fails_safely(monkeypatch):
    monkeypatch.setattr(
        'urllib.request.OpenerDirector.open',
        lambda _self, _req, timeout: io.BytesIO(b'x' * (MAX_RESPONSE_BYTES + 1)),
    )
    assert GroqInterpreter('gsk_synthetic').interpret('milk') == Interpretation('provider_error')

    monkeypatch.setattr(
        'urllib.request.OpenerDirector.open',
        lambda _self, _req, timeout: io.BytesIO(b'{"choices": []}'),
    )
    assert GroqInterpreter('gsk_synthetic').interpret('milk') == Interpretation('provider_error')


def test_empty_or_oversized_user_message_skips_groq(monkeypatch):
    def fail_open(_self, _req, timeout):
        raise AssertionError('Groq must not be called')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fail_open)
    interpreter = GroqInterpreter('gsk_synthetic')
    assert interpreter.interpret('   ').kind == 'clarify'
    assert interpreter.interpret('a' * 201).kind == 'clarify'
