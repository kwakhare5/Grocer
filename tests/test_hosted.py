import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.hosted import create_app


def test_hosted_composition_stays_disabled():
    client = TestClient(create_app('synthetic-secret', database_url='dbname=unused',
                                   encryption_key=Fernet.generate_key(), allowed_user_id=123))
    assert client.post('/connect').status_code == 503
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    assert client.post('/telegram/webhook', headers=headers, json={'update_id': 1}).status_code == 503


@pytest.mark.parametrize('config', [
    {'database_url': 'dbname=unused'},
    {'database_url': 'dbname=unused', 'encryption_key': b'invalid', 'allowed_user_id': 123},
    {'database_url': 'dbname=unused', 'encryption_key': Fernet.generate_key(), 'allowed_user_id': 0},
])
def test_hosted_composition_rejects_invalid_configuration(config):
    with pytest.raises(ValueError):
        create_app('synthetic-secret', **config)


def test_hosted_boundaries_fail_closed():
    client = TestClient(create_app('synthetic-secret'))
    assert client.get('/').status_code == 200
    assert client.get('/static/connect.js').status_code == 200
    assert client.post('/connect').status_code == 503
    assert client.post('/telegram/webhook', json={}).status_code == 403
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json={}).status_code == 503


def test_hosted_safe_mode_rejects_processing():
    from cryptography.fernet import Fernet

    from app.confirmed_connections import ConfirmedConnections
    from app.pending_connection import PendingConnection, PendingConnections
    from app.telegram_webhook import create_app as webhook_app

    pending = PendingConnections(123)
    reference = pending.add(PendingConnection('synthetic', None))
    store = ConfirmedConnections('dbname=unused', Fernet.generate_key(), 123)
    client = TestClient(webhook_app('synthetic-secret', pending, store, hosted_safe=True))
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}
    update = {'update_id': 43, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 503
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 503
    assert pending.handoff_url('ExampleBot', reference).endswith(reference)
