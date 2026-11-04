import email.message
import io
import json
import time
from urllib.error import HTTPError

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import (
    GROQ_URL,
    GroqInterpreter,
    Interpretation,
    parse_interpretation,
)
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app
from tests.cart_fakes import (
    json_response,
    make_cart_item,
    post_callback,
    post_text,
    swiggy_result,
)


def _addresses_payload(items=None, *, default_id='addr-home'):
    if items is None:
        items = [
            {
                'id': 'addr-home',
                'addressLine': '12 Green Lane',
                'phoneNumber': '9876543210',
                'addressCategory': 'HOME',
                'addressTag': 'Home',
            },
            {
                'id': 'addr-office',
                'addressLine': '45 Tech Park',
                'phoneNumber': '9123456789',
                'addressCategory': 'WORK',
                'addressTag': 'Office',
            },
        ]
    return {
        'addresses': items,
        'pagination': {'total': len(items), 'hasMore': False},
        'resolution': {'defaultAddressId': default_id if items else None},
    }


def _make_client(local_test_dsn, *, token='tok', refresh_token='ref', expires_at=2000000000):
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    pending = PendingConnections(user_id)
    if token is not None:
        store.save(user_id, PendingConnection(token, refresh_token, expires_at=expires_at))
    app = create_app('secret', pending, store, interpreter=GroqInterpreter('gsk_synthetic'))
    return TestClient(app), store


def _install_boundary(monkeypatch, *, groq_queue, addresses_fn, cart_items=None, on_refresh=None):
    calls = []
    idx = [0]

    def fake_open(_self, request, timeout):
        if request.full_url == GROQ_URL:
            obj = groq_queue[min(idx[0], len(groq_queue) - 1)]
            idx[0] += 1
            return json_response({'choices': [{'message': {'content': json.dumps(obj)}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
            client_module._LAST_CALL = 0.0
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            if method == 'notifications/initialized':
                resp = io.BytesIO(b'')
                resp.status = 202
                return resp
            if method == 'initialize':
                return swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                return swiggy_result(
                    {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart', 'clear_cart')]},
                    payload['id'],
                )
            name = payload['params']['name']
            args = payload['params']['arguments']
            calls.append((name, args))
            if name == 'get_addresses':
                result = addresses_fn()
                if isinstance(result, Exception):
                    raise result
                return swiggy_result({'structuredContent': result}, payload['id'])
            if name == 'search_products':
                return swiggy_result({'structuredContent': {
                    'products': [{
                        'displayName': 'Amul Taaza',
                        'inStock': True,
                        'isAvail': True,
                        'variations': [{
                            'spinId': 'spin-milk',
                            'skuId': 'sku-milk',
                            'quantityDescription': '1 L',
                            'price': {'offerPrice': 68},
                            'isInStockAndAvailable': True,
                        }],
                    }],
                    'similarProducts': [],
                }}, payload['id'])
            if name == 'get_cart':
                return swiggy_result({'structuredContent': {'items': cart_items if cart_items is not None else []}}, payload['id'])
            if name == 'update_cart':
                return swiggy_result({'structuredContent': {'success': True, 'data': {}}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)
    if on_refresh is not None:
        monkeypatch.setattr('app.shopping_session.refresh_token', on_refresh)
    return calls


def test_parse_address_list_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('address_list')
    assert parse_interpretation(json.dumps({
        'intent': 'address_list', 'query': 'home', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_list_and_select_active_address_reused_for_search_and_add_but_not_remove(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 68)
    calls = _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'cart_add', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
            {'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=_addresses_payload,
        cart_items=[milk],
    )
    client, _ = _make_client(local_test_dsn)

    body = post_text(client, 'show my addresses', update_id=6001).json()
    assert '9876543210' not in body['text']
    assert '9123456789' not in body['text']
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 2
    assert rows[1][0]['text'].startswith('Office:')
    assert rows[1][0]['callback_data'].startswith('sa_')
    office_key = rows[1][0]['callback_data']
    home_key = rows[0][0]['callback_data']

    tap = post_callback(client, office_key, update_id=6002, callback_id='cb-addr').json()
    assert '45 Tech Park' in tap['text']
    assert 'not changed' in tap['text'].lower()

    # Replaying sibling button from the same group fails cleanly.
    replay = post_callback(client, home_key, update_id=6003, callback_id='cb-addr2').json()
    assert 'expired' in replay['text'].lower()

    # Wrong sender is ignored.
    wrong = post_callback(client, office_key, update_id=6004, user_id=999, callback_id='cb-wrong').json()
    assert wrong == {'ok': True}

    post_text(client, 'milk', update_id=6005)
    post_text(client, 'add milk', update_id=6006)
    post_text(client, 'remove milk', update_id=6007)

    search_calls = [args for name, args in calls if name == 'search_products']
    assert all(args['addressId'] == 'addr-office' for args in search_calls)

    update_calls = [args for name, args in calls if name == 'update_cart']
    assert update_calls[0]['selectedAddressId'] == 'addr-office'
    assert 'selectedAddressId' not in update_calls[1]


def test_active_address_survives_token_refresh_and_falls_back_if_removed(local_test_dsn, monkeypatch):
    current_addresses = [_addresses_payload()]
    refreshed = []

    def fake_refresh(_rt):
        refreshed.append(True)
        return PendingConnection('tok-new', 'ref-new', expires_at=int(time.time()) + 3600)

    calls = _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=lambda: current_addresses[0],
        on_refresh=fake_refresh,
    )
    client, store = _make_client(local_test_dsn)

    body = post_text(client, 'show my addresses', update_id=6101).json()
    office_key = body['reply_markup']['inline_keyboard'][1][0]['callback_data']
    post_callback(client, office_key, update_id=6102, callback_id='cb-a')

    # Force expiry so next call triggers token refresh (producing new snapshot bytes).
    store.save(42, PendingConnection('tok-old', 'ref-old', expires_at=int(time.time()) + 10))

    post_text(client, 'milk', update_id=6103)
    assert refreshed == [True]
    assert [args['addressId'] for name, args in calls if name == 'search_products'] == ['addr-office']

    # Now Swiggy no longer returns addr-office -> falls back to default (addr-home).
    current_addresses[0] = _addresses_payload(
        items=[{
            'id': 'addr-home',
            'addressLine': '12 Green Lane',
            'phoneNumber': '9876543210',
            'addressCategory': 'HOME',
            'addressTag': 'Home',
        }],
        default_id='addr-home',
    )
    post_text(client, 'milk', update_id=6104)
    assert [args['addressId'] for name, args in calls if name == 'search_products'] == ['addr-office', 'addr-home']


def test_disconnect_clears_active_address(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=_addresses_payload,
    )
    client, store = _make_client(local_test_dsn)

    body = post_text(client, 'show my addresses', update_id=6201).json()
    office_key = body['reply_markup']['inline_keyboard'][1][0]['callback_data']
    post_callback(client, office_key, update_id=6202, callback_id='cb-a')

    disc_req = post_text(client, '/disconnect', update_id=6203).json()
    disc_key = disc_req['reply_markup']['inline_keyboard'][0][0]['callback_data']
    disc_ans = post_callback(client, disc_key, update_id=6204, callback_id='cb-d').json()
    assert disc_ans['text'] == 'Swiggy disconnected.'

    # Re-seed connection to simulate new sign-in; Active Address must be cleared (uses default addr-home).
    store.save(42, PendingConnection('tok-2', 'ref-2', expires_at=2000000000))
    post_text(client, 'milk', update_id=6205)
    assert [args['addressId'] for name, args in calls if name == 'search_products'] == ['addr-home']


def test_address_list_empty_error_expired_and_rate_limit(local_test_dsn, monkeypatch):
    groq_addr = [{'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None}]

    _install_boundary(monkeypatch, groq_queue=groq_addr, addresses_fn=lambda: _addresses_payload(items=[]))
    client, _ = _make_client(local_test_dsn)
    assert 'no saved' in post_text(client, 'show my addresses', update_id=6301).json()['text'].lower()

    _install_boundary(monkeypatch, groq_queue=groq_addr, addresses_fn=lambda: RuntimeError('boom'))
    assert 'could not load' in post_text(client, 'show my addresses', update_id=6302).json()['text'].lower()

    headers = email.message.Message()
    headers['Retry-After'] = '9'
    _install_boundary(
        monkeypatch,
        groq_queue=groq_addr,
        addresses_fn=lambda: HTTPError('https://mcp.swiggy.com/im', 429, 'Too Many Requests', headers, None),
    )
    assert '9 seconds' in post_text(client, 'show my addresses', update_id=6303).json()['text']

    expired_client, _ = _make_client(local_test_dsn, token='old', refresh_token=None, expires_at=1)
    assert 'sign in' in post_text(expired_client, 'show my addresses', update_id=6304).json()['text'].lower()


def test_disconnect_wipes_choices_timers_and_session_cache(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=_addresses_payload,
    )
    client, store = _make_client(local_test_dsn)

    first = post_text(client, 'show my addresses', update_id=6401).json()
    office_key = first['reply_markup']['inline_keyboard'][1][0]['callback_data']
    post_callback(client, office_key, update_id=6402, callback_id='cb-a1')

    second = post_text(client, 'show my addresses', update_id=6403).json()
    pending_sa_key = second['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert client_module._SESSION_CACHE is not None

    disc_req = post_text(client, '/disconnect', update_id=6404).json()
    disc_key = disc_req['reply_markup']['inline_keyboard'][0][0]['callback_data']

    # Wrong sender ignored; connection and cache stay intact.
    assert post_callback(client, disc_key, update_id=6405, user_id=999, callback_id='cb-w').json() == {'ok': True}
    assert store.snapshot(42) is not None
    assert client_module._SESSION_CACHE is not None

    assert post_callback(client, disc_key, update_id=6406, callback_id='cb-d1').json()['text'] == 'Swiggy disconnected.'
    assert store.snapshot(42) is None
    assert client_module._SESSION_CACHE is None

    # Replay of disconnect button and pre-disconnect address button both fail cleanly.
    assert 'no longer active' in post_callback(client, disc_key, update_id=6407, callback_id='cb-d2').json()['text'].lower()
    assert 'expired' in post_callback(client, pending_sa_key, update_id=6408, callback_id='cb-stale').json()['text'].lower()

    # Re-seed connection: Active Address was cleared, so default addr-home is used.
    store.save(42, PendingConnection('tok-2', 'ref-2', expires_at=2000000000))
    post_text(client, 'milk', update_id=6409)
    assert [args['addressId'] for name, args in calls if name == 'search_products'] == ['addr-home']


def test_disconnect_failure_preserves_connection_and_in_memory_state(local_test_dsn, monkeypatch):
    import psycopg

    _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=_addresses_payload,
    )
    client, store = _make_client(local_test_dsn)

    body = post_text(client, 'show my addresses', update_id=6501).json()
    office_key = body['reply_markup']['inline_keyboard'][1][0]['callback_data']
    assert client_module._SESSION_CACHE is not None

    disc_req = post_text(client, '/disconnect', update_id=6502).json()
    disc_key = disc_req['reply_markup']['inline_keyboard'][0][0]['callback_data']

    def fail_delete(_user_id, _snapshot):
        raise psycopg.OperationalError('db unavailable')

    monkeypatch.setattr(store, 'delete_if_current', fail_delete)
    ans = post_callback(client, disc_key, update_id=6503, callback_id='cb-df').json()
    assert 'could not confirm disconnection' in ans['text'].lower()
    assert store.snapshot(42) is not None
    assert client_module._SESSION_CACHE is not None
    # Pending address button remained valid because disconnect did not succeed.
    assert '45 Tech Park' in post_callback(client, office_key, update_id=6504, callback_id='cb-ok').json()['text']


def test_reconnect_wipes_prior_in_memory_choices_and_session_cache(local_test_dsn, monkeypatch):
    calls = _install_boundary(
        monkeypatch,
        groq_queue=[
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
            {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        ],
        addresses_fn=_addresses_payload,
    )
    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    pending = PendingConnections(user_id)
    store.save(user_id, PendingConnection('tok-old', 'ref-old', expires_at=2000000000))
    client = TestClient(create_app('secret', pending, store, interpreter=GroqInterpreter('gsk_synthetic')))

    first = post_text(client, 'show my addresses', update_id=6601).json()
    office_key = first['reply_markup']['inline_keyboard'][1][0]['callback_data']
    post_callback(client, office_key, update_id=6602, callback_id='cb-r1')

    second = post_text(client, 'show my addresses', update_id=6603).json()
    pending_sa_key = second['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert client_module._SESSION_CACHE is not None

    ref = pending.add(PendingConnection('tok-new', 'ref-new', expires_at=2000000000))
    start_reply = post_text(client, f'/start {ref}', update_id=6604).json()
    confirm_key = start_reply['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert post_callback(client, confirm_key, update_id=6605, callback_id='cb-rc').json()['text'] == 'Swiggy connected.'

    assert client_module._SESSION_CACHE is None
    assert 'expired' in post_callback(client, pending_sa_key, update_id=6606, callback_id='cb-st').json()['text'].lower()
    post_text(client, 'milk', update_id=6607)
    assert [args['addressId'] for name, args in calls if name == 'search_products'] == ['addr-home']
