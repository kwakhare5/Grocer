import io
import json
from urllib.error import HTTPError

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app


def _json_response(payload):
    return io.BytesIO(json.dumps(payload).encode('utf-8'))


def _update(text, user_id=42):
    return {
        'update_id': 1001,
        'message': {
            'from': {'id': user_id},
            'chat': {'id': user_id, 'type': 'private'},
            'text': text,
        },
    }


def _swiggy_result(payload, request_id):
    return _json_response({'jsonrpc': '2.0', 'id': request_id, 'result': payload})


def _install_http_boundary(monkeypatch, *, groq_handler, swiggy_calls):
    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return groq_handler(request)
        if request.full_url == 'https://mcp.swiggy.com/im':
            client_module._LAST_CALL = 0.0
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            swiggy_calls.append(method)
            if method == 'notifications/initialized':
                response = io.BytesIO(b'')
                response.status = 202
                return response
            if method == 'initialize':
                return _swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                return _swiggy_result(
                    {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]},
                    payload['id'],
                )
            if payload['params']['name'] == 'get_addresses':
                return _swiggy_result({'structuredContent': {'success': True, 'data': {
                    'addresses': [{'id': 'addr-1', 'addressLine': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}}, payload['id'])
            if payload['params']['name'] == 'search_products':
                swiggy_calls.append(('query', payload['params']['arguments']['query']))
                return _swiggy_result({'structuredContent': {'success': True, 'data': {
                    'products': [{
                        'displayName': 'Amul Taaza Milk',
                        'inStock': True,
                        'isAvail': True,
                        'variations': [{
                            'isInStockAndAvailable': True,
                            'quantityDescription': '1 L',
                            'price': {'offerPrice': 54},
                        }],
                    }],
                }}}, payload['id'])
        raise AssertionError(f'Unexpected URL: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr('app.instamart_client._LAST_CALL', 0.0)


def _client(local_test_dsn):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', None, expires_at=2000000000))
    pending = PendingConnections(user_id)
    interpreter = GroqInterpreter('gsk_synthetic')
    app = create_app('secret', pending, store, interpreter=interpreter)
    return TestClient(app)


def test_search_intent_returns_grounded_reply_with_normalized_query(local_test_dsn, monkeypatch):
    swiggy_calls = []

    def groq(_request):
        return _json_response({'choices': [{'message': {'content': json.dumps({
            'intent': 'search', 'query': 'Amul milk', 'quantity': None, 'prompt': None, 'items': None,
        })}}]})

    _install_http_boundary(monkeypatch, groq_handler=groq, swiggy_calls=swiggy_calls)
    response = _client(local_test_dsn).post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=_update('doodh kitne ka hai?'),
    )
    assert response.status_code == 200
    assert response.json()['text'] == 'Amul Taaza Milk — 1 L — ₹54'
    assert ('query', 'Amul milk') in swiggy_calls


@pytest.mark.parametrize('text,model_obj,expected_substring', [
    (
        'milk and bread',
        {'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': 'Which item first: milk or bread?', 'items': None},
        'Which item first: milk or bread?',
    ),
    (
        'checkout now',
        {'intent': 'write_blocked', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        'turned off here',
    ),
    (
        'show my go-to items',
        {'intent': 'not_yet_supported', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        'not supported yet',
    ),
    (
        'hi',
        {'intent': 'chat_help', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        'quick button below',
    ),
])
def test_non_search_intents_never_call_swiggy(local_test_dsn, monkeypatch, text, model_obj, expected_substring):
    swiggy_calls = []

    def groq(_request):
        return _json_response({'choices': [{'message': {'content': json.dumps(model_obj)}}]})

    _install_http_boundary(monkeypatch, groq_handler=groq, swiggy_calls=swiggy_calls)
    response = _client(local_test_dsn).post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=_update(text),
    )
    assert response.status_code == 200
    assert expected_substring in response.json()['text']
    assert swiggy_calls == []


def test_privacy_block_and_provider_error_never_call_swiggy(local_test_dsn, monkeypatch):
    swiggy_calls = []
    groq_calls = []

    def groq(_request):
        groq_calls.append(1)
        raise HTTPError(GROQ_URL, 503, 'down', {}, None)

    _install_http_boundary(monkeypatch, groq_handler=groq, swiggy_calls=swiggy_calls)
    client = _client(local_test_dsn)

    privacy_resp = client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=_update('call 9876543210 for milk'),
    )
    assert privacy_resp.status_code == 200
    assert 'phone numbers or email' in privacy_resp.json()['text']
    assert groq_calls == []
    assert swiggy_calls == []

    err_resp = client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=_update('is butter in stock?'),
    )
    assert err_resp.status_code == 200
    assert 'could not understand' in err_resp.json()['text'].lower()
    assert len(groq_calls) == 1
    assert swiggy_calls == []


@pytest.mark.parametrize('command', ['/start', '/disconnect', '/help'])
def test_slash_commands_bypass_groq_and_swiggy(local_test_dsn, monkeypatch, command):
    groq_calls = []
    swiggy_calls = []

    def groq(_request):
        groq_calls.append(1)
        raise AssertionError('Groq must not be called for slash commands')

    _install_http_boundary(monkeypatch, groq_handler=groq, swiggy_calls=swiggy_calls)
    response = _client(local_test_dsn).post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=_update(command),
    )
    assert response.status_code == 200
    assert groq_calls == []
    assert swiggy_calls == []
