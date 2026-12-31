import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.confirmed_connections import ConfirmedConnections
from app.conversation import (
    GROQ_URL,
    GroqInterpreter,
    Interpretation,
    parse_interpretation,
)
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import json_response, post_text


def test_parse_support_handoff_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'support_handoff', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('support_handoff')
    assert parse_interpretation(json.dumps({
        'intent': 'support_handoff', 'query': 'refund', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_support_handoff_makes_zero_swiggy_calls_and_points_to_app(local_test_dsn, monkeypatch):
    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return json_response({'choices': [{'message': {'content': json.dumps({
                'intent': 'support_handoff', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
            })}}]})
        raise AssertionError(f'Support handoff must never call Swiggy: {request.full_url}')

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 42)
    store.save(42, PendingConnection('tok', None, expires_at=2000000000))
    client = TestClient(create_app('secret', PendingConnections(42), store, interpreter=GroqInterpreter('gsk_synthetic')))

    text = post_text(client, 'I want a refund for my missing item', update_id=9501).json()['text']
    assert 'swiggy app' in text.lower()
    assert 'does not handle' in text.lower()
