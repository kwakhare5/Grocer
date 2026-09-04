from secrets import randbits

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.production import create_production_app


def settings(dsn='dbname=unused'):
    return {'GROCER_HOSTED_ENABLED': '1', 'GROCER_WEBHOOK_SECRET': 'secret',
            'GROCER_DATABASE_URL': dsn, 'GROCER_ENCRYPTION_KEY': Fernet.generate_key().decode(),
            'GROCER_TELEGRAM_USER_ID': '123', 'GROCER_CLIENT_ID': 'client',
            'GROCER_CALLBACK_URL': 'https://example.test/oauth/callback',
            'GROCER_REGISTERED_CALLBACK_URL': 'https://example.test/oauth/callback',
            'GROCER_BOT_USERNAME': 'ExampleBot', 'GROCER_TELEGRAM_TOKEN': '123:synthetic',
            'GROCER_CALLBACK_VERIFIED': '1', 'GROCER_LOGGING_VERIFIED': '1',
            'GROCER_SINGLE_PROCESS': '1'}


def test_disabled_by_default():
    client = TestClient(create_production_app({'GROCER_WEBHOOK_SECRET': 'secret'}))
    assert client.get('/connect/start').status_code == 404
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json={}).status_code == 503


@pytest.mark.parametrize('key,value', [('GROCER_CALLBACK_VERIFIED', '0'),
    ('GROCER_LOGGING_VERIFIED', '0'), ('GROCER_SINGLE_PROCESS', '0'),
    ('WEB_CONCURRENCY', '2'), ('LIVE_CHECKOUT_ENABLED', 'true'),
    ('GROCER_REGISTERED_CALLBACK_URL', 'https://other.test/oauth/callback')])
def test_missing_prerequisite_fails_closed(key, value):
    config = settings()
    config[key] = value
    with pytest.raises(ValueError):
        create_production_app(config)


def test_hosted_disconnect_and_uncertain_send_are_not_retried(local_test_dsn):
    sent = []
    def uncertain(action):
        sent.append(action)
        raise OSError('synthetic failure')
    config = settings(local_test_dsn)
    client = TestClient(create_production_app(config, outbound=uncertain))
    update = {'update_id': randbits(62), 'message': {'from': {'id': 123},
              'chat': {'id': 123, 'type': 'private'}, 'text': '/disconnect'}}
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 503
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 200
    assert len(sent) == 1
    assert sent[0]['text'] in ('No Swiggy connection is stored.', 'Disconnect your Swiggy account?')
