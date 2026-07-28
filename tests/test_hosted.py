from fastapi.testclient import TestClient

from app.hosted import create_app


def test_hosted_boundaries_fail_closed():
    client = TestClient(create_app('synthetic-secret'))
    assert client.get('/').status_code == 200
    assert client.get('/static/connect.js').status_code == 200
    assert client.post('/connect').status_code == 503
    assert client.post('/telegram/webhook', json={}).status_code == 403
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json={}).status_code == 503


def test_hosted_safe_mode_rejects_replayed_updates():
    from app.pending_connection import PendingConnections
    from app.confirmed_connections import ConfirmedConnections
    from cryptography.fernet import Fernet
    from app.telegram_webhook import create_app as webhook_app

    pending = PendingConnections(123)
    store = ConfirmedConnections('dbname=unused', Fernet.generate_key(), 123)
    client = TestClient(webhook_app('synthetic-secret', pending, store, hosted_safe=True))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    update = {'update_id': 42, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/disconnect'}}
    assert client.post('/telegram/webhook', headers=headers, json=update).json() == {'ok': True}
    assert client.post('/telegram/webhook', headers=headers, json=update).json() == {'ok': True}
    assert client.post('/telegram/webhook', headers=headers, json={'message': {}}).status_code == 400


def test_hosted_safe_mode_does_not_repeat_confirmation_prompt():
    from app.pending_connection import PendingConnection, PendingConnections
    from app.confirmed_connections import ConfirmedConnections
    from cryptography.fernet import Fernet
    from app.telegram_webhook import create_app as webhook_app

    pending = PendingConnections(123)
    reference = pending.add(PendingConnection('synthetic', None))
    store = ConfirmedConnections('dbname=unused', Fernet.generate_key(), 123)
    client = TestClient(webhook_app('synthetic-secret', pending, store, hosted_safe=True))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    update = {'update_id': 43, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    assert client.post('/telegram/webhook', headers=headers, json=update).json()['method'] == 'sendMessage'
    assert client.post('/telegram/webhook', headers=headers, json=update).json() == {'ok': True}
