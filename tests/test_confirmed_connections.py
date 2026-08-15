import asyncio
import os
import threading
import time
from urllib.error import URLError

import httpx
import psycopg
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient

from app.confirmed_connections import ConfirmedConnections
from app.local_runner import create_pilot_app
from app.local_signin import create_handoff
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app


@pytest.fixture
def store(local_test_dsn):
    return ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 123)


def test_confirmed_connection_can_be_read_by_selected_user(store):
    credential = PendingConnection(access_token='synthetic-access', refresh_token='synthetic-refresh', expires_at=2000000000)
    store.save(123, credential)
    restored = store.load(123)
    assert restored.access_token == 'synthetic-access'
    assert restored.refresh_token == 'synthetic-refresh'
    assert restored.expires_at == 2000000000


def test_unselected_user_cannot_read_or_replace_connection(store):
    credential = PendingConnection(access_token='synthetic-access', refresh_token=None)
    store.save(123, credential)
    with pytest.raises(PermissionError):
        store.load(456)
    with pytest.raises(PermissionError):
        store.save(456, credential)
    assert store.load(123).access_token == 'synthetic-access'


def test_stale_refresh_cannot_replace_a_newer_connection(store):
    store.save(123, PendingConnection(access_token='old', refresh_token='old-refresh', expires_at=1))
    snapshot = store.snapshot(123)
    store.save(123, PendingConnection(access_token='new', refresh_token='new-refresh', expires_at=2000000000))
    assert not store.replace_if_current(123, snapshot, PendingConnection(access_token='stale-refresh', refresh_token='stale', expires_at=2000000000))
    assert store.load(123).access_token == 'new'


def test_current_refresh_replaces_both_tokens_and_expiry(store):
    store.save(123, PendingConnection(access_token='old', refresh_token='old-refresh', expires_at=1, refresh_uncertain=True))
    snapshot = store.snapshot(123)
    updated = PendingConnection(access_token='new', refresh_token='new-refresh', expires_at=2000000000)
    assert store.replace_if_current(123, snapshot, updated)
    saved = store.load(123)
    assert (saved.access_token, saved.refresh_token, saved.expires_at, saved.refresh_uncertain) == ('new', 'new-refresh', 2000000000, False)


def test_database_does_not_store_plaintext_tokens(store):
    store.save(123, PendingConnection(access_token='unique-synthetic-token', refresh_token='synthetic-refresh'))
    with psycopg.connect(os.environ['GROCER_TEST_DATABASE_URL']) as connection:
        row = connection.execute('SELECT encrypted_payload FROM grocer_confirmed_connections WHERE telegram_user_id = %s', (123,)).fetchone()
    assert b'unique-synthetic-token' not in bytes(row[0])
    assert b'synthetic-refresh' not in bytes(row[0])


def test_wrong_key_fails_closed(store):
    store.save(123, PendingConnection(access_token='synthetic-access', refresh_token=None))
    other = ConfirmedConnections(os.environ['GROCER_TEST_DATABASE_URL'], Fernet.generate_key(), 123)
    with pytest.raises(InvalidToken):
        other.load(123)


def test_confirmed_connection_survives_application_restart(local_test_dsn):
    dsn = local_test_dsn
    key = Fernet.generate_key()
    ConfirmedConnections(dsn, key, 123).save(123, PendingConnection(access_token='synthetic-after-restart', refresh_token=None))
    assert ConfirmedConnections(dsn, key, 123).load(123).access_token == 'synthetic-after-restart'


def test_private_start_returns_a_button_not_credentials(store):
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='synthetic-secret-access', refresh_token=None))
    client = TestClient(create_app('synthetic-secret', pending, store))
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    response = client.post('/telegram/webhook', headers=headers, json=start)
    assert response.status_code == 200
    assert response.json()['method'] == 'sendMessage'
    assert response.json()['chat_id'] == 123
    assert response.json()['reply_markup']['inline_keyboard'][0][0]['callback_data'] != reference
    assert 'synthetic-secret-access' not in response.text
    retry = client.post('/telegram/webhook', headers=headers, json=start).json()
    assert retry['text'] == 'This link is no longer active. Please sign in again.'


def test_local_pilot_shares_handoff_with_telegram_handler(store):
    pending = PendingConnections(123)
    app = create_pilot_app('synthetic-client', 'http://localhost:8765/oauth/callback', 'ExampleBot', 'synthetic-secret', pending, store)
    client = TestClient(app)
    url = create_handoff(PendingConnection(access_token='synthetic-access', refresh_token=None), pending, 'ExampleBot')
    reference = url.split('start=', 1)[1]
    update = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    response = client.post('/internal/telegram/webhook', headers=headers, json=update)
    button = response.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'callback_query': {'id': 'query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    assert client.post('/internal/telegram/webhook', headers=headers, json=callback).status_code == 200
    assert store.load(123).access_token == 'synthetic-access'


def test_wrong_user_start_and_callback_cannot_replace_connection(store):
    store.save(123, PendingConnection(access_token='previous', refresh_token=None))
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='new', refresh_token=None))
    client = TestClient(create_app('synthetic-secret', pending, store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    wrong = {'message': {'from': {'id': 456}, 'chat': {'id': 456, 'type': 'private'}, 'text': '/start ' + reference}}
    assert client.post('/telegram/webhook', headers=headers, json=wrong).json() == {'ok': True}
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    assert client.post('/telegram/webhook', json=start).status_code == 403
    button = client.post('/telegram/webhook', headers=headers, json=start).json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'callback_query': {'id': 'synthetic-query', 'from': {'id': 456}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    assert client.post('/telegram/webhook', headers=headers, json=callback).json() == {'ok': True}
    assert store.load(123).access_token == 'previous'
    callback['callback_query']['from']['id'] = 123
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    assert store.load(123).access_token == 'new'


def test_only_authenticated_current_button_replaces_existing_connection(store):
    store.save(123, PendingConnection(access_token='previous', refresh_token=None))
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='new', refresh_token=None))
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    client = TestClient(create_app('synthetic-secret', pending, store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    button = client.post('/telegram/webhook', headers=headers, json=start).json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'callback_query': {'id': 'synthetic-query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    assert client.post('/telegram/webhook', json=callback).status_code == 403
    assert store.load(123).access_token == 'previous'
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    assert store.load(123).access_token == 'new'
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    assert store.load(123).access_token == 'new'


def test_older_confirmation_cannot_replace_newer_connection(store):
    pending = PendingConnections(123)
    client = TestClient(create_app('synthetic-secret', pending, store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    buttons = []
    for token in ('old', 'new'):
        reference = pending.add(PendingConnection(access_token=token, refresh_token=None))
        start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
        buttons.append(client.post('/telegram/webhook', headers=headers, json=start).json()['reply_markup']['inline_keyboard'][0][0]['callback_data'])
    for button in reversed(buttons):
        callback = {'callback_query': {'id': 'query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
        client.post('/telegram/webhook', headers=headers, json=callback)
    assert store.load(123).access_token == 'new'


def test_failed_newer_confirmation_does_not_invalidate_older_one(store):
    store.save(123, PendingConnection(access_token='previous', refresh_token=None))
    pending = PendingConnections(123)
    broken = ConfirmedConnections('host=127.0.0.1 port=1 dbname=grocer_test user=postgres connect_timeout=1', Fernet.generate_key(), 123)
    client = TestClient(create_app('synthetic-secret', pending, store))
    failing = TestClient(create_app('synthetic-secret', pending, broken))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    buttons = []
    for token in ('old', 'new'):
        reference = pending.add(PendingConnection(access_token=token, refresh_token=None))
        start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
        buttons.append(client.post('/telegram/webhook', headers=headers, json=start).json()['reply_markup']['inline_keyboard'][0][0]['callback_data'])
    def callback(button):
        return {'callback_query': {'id': 'query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    assert failing.post('/telegram/webhook', headers=headers, json=callback(buttons[1])).json()['text'] == 'Could not confirm. Please sign in again.'
    assert store.load(123).access_token == 'previous'
    assert client.post('/telegram/webhook', headers=headers, json=callback(buttons[0])).json()['text'] == 'Swiggy connected.'
    assert store.load(123).access_token == 'old'


def test_failed_database_connection_keeps_existing_connection(store):
    store.save(123, PendingConnection(access_token='previous', refresh_token=None))
    broken = ConfirmedConnections('host=127.0.0.1 port=1 dbname=grocer_test user=postgres connect_timeout=1', Fernet.generate_key(), 123)
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='new', refresh_token=None))
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    button = pending.begin_confirmation(start)
    callback = {'callback_query': {'id': 'synthetic-query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    client = TestClient(create_app('synthetic-secret', pending, broken))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    response = client.post('/telegram/webhook', headers=headers, json=callback)
    assert response.status_code == 200
    assert response.json() == {'method': 'answerCallbackQuery', 'callback_query_id': 'synthetic-query', 'text': 'Could not confirm. Please sign in again.', 'show_alert': True}
    assert store.load(123).access_token == 'previous'
    response = client.post('/telegram/webhook', headers=headers, json=callback)
    assert response.status_code == 200
    assert response.json()['text'] == 'This confirmation is no longer active. If needed, sign in again.'
    assert store.load(123).access_token == 'previous'
    restarted = TestClient(create_app('synthetic-secret', PendingConnections(123), broken))
    response = restarted.post('/telegram/webhook', headers=headers, json=callback)
    assert response.json()['text'] == 'This confirmation is no longer active. If needed, sign in again.'


def test_slow_database_save_does_not_block_other_requests(store, local_test_dsn):
    store.save(123, PendingConnection(access_token='previous', refresh_token=None))
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='new', refresh_token=None))
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    button = pending.begin_confirmation(start)
    callback = {'callback_query': {'id': 'synthetic-query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    app = create_app('synthetic-secret', pending, store)
    locked = threading.Event()

    def hold_row():
        with psycopg.connect(local_test_dsn) as connection:
            connection.execute('SELECT telegram_user_id FROM grocer_confirmed_connections WHERE telegram_user_id = %s FOR UPDATE', (123,))
            locked.set()
            time.sleep(2)

    thread = threading.Thread(target=hold_row)
    thread.start()
    assert locked.wait(5)

    async def exercise():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url='http://test') as client:
            started = time.monotonic()
            task = asyncio.create_task(client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json=callback))
            await asyncio.sleep(0.1)
            response = await client.get('/not-a-route')
            elapsed = time.monotonic() - started
            await task
            return response.status_code, elapsed

    try:
        status, elapsed = asyncio.run(exercise())
        assert status == 404
        assert elapsed < 1.0
    finally:
        thread.join(timeout=5)


def test_disconnect_requires_current_button_from_selected_user(store):
    store.save(123, PendingConnection(access_token='synthetic-access', refresh_token=None))
    client = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    message = {'update_id': 101, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/disconnect'}}
    response = client.post('/telegram/webhook', headers=headers, json=message)
    button = response.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert store.load(123) is not None
    callback = {'callback_query': {'id': 'synthetic-query', 'from': {'id': 456}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    client.post('/telegram/webhook', headers=headers, json=callback)
    assert store.load(123) is not None
    callback['callback_query']['from']['id'] = 123
    result = client.post('/telegram/webhook', headers=headers, json=callback)
    assert result.json()['text'] == 'Swiggy disconnected.'
    assert store.load(123) is None
    client.post('/telegram/webhook', headers=headers, json=callback)
    assert store.load(123) is None


def test_old_disconnect_button_cannot_delete_a_new_connection(store):
    store.save(123, PendingConnection(access_token='old', refresh_token=None))
    client = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    message = {'update_id': 102, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/disconnect'}}
    button = client.post('/telegram/webhook', headers=headers, json=message).json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    store.save(123, PendingConnection(access_token='new', refresh_token=None))
    callback = {'callback_query': {'id': 'query', 'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': button}}
    response = client.post('/telegram/webhook', headers=headers, json=callback)
    assert response.json()['text'] == 'Connection changed. Please try again.'
    assert store.load(123).access_token == 'new'


def test_shopping_with_expired_connection_and_no_refresh_requires_sign_in(store):
    store.save(123, PendingConnection(access_token='synthetic-expired', refresh_token=None, expires_at=1))
    client = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    update = {'update_id': 103, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    response = client.post('/telegram/webhook', headers=headers, json=update)
    assert response.json()['text'] == 'Please sign in to Swiggy again.'


def test_uncertain_refresh_is_not_retried_and_requires_sign_in(store, monkeypatch):
    store.save(123, PendingConnection(access_token='synthetic', refresh_token='synthetic-refresh', expires_at=1))
    attempts = []

    def offline(*_args, **_kwargs):
        attempts.append(True)
        raise URLError('offline')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', offline)
    client = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    update = {'update_id': 104, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    assert client.post('/telegram/webhook', headers=headers, json=update).json()['text'] == 'Please sign in to Swiggy again.'
    assert client.post('/telegram/webhook', headers=headers, json=update).json()['text'] == 'Please sign in to Swiggy again.'
    assert len(attempts) == 1
    assert store.load(123).refresh_token == 'synthetic-refresh'
    restarted = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    assert restarted.post('/telegram/webhook', headers=headers, json=update).json()['text'] == 'Please sign in to Swiggy again.'
    assert len(attempts) == 1
