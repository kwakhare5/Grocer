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
            'GROCER_SINGLE_PROCESS': '1', 'GROQ_API_KEY': 'gsk_synthetic'}


def test_disabled_by_default():
    client = TestClient(create_production_app({'GROCER_WEBHOOK_SECRET': 'secret'}))
    assert client.get('/connect/start').status_code == 404
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json={}).status_code == 503


@pytest.mark.parametrize('key,value', [('GROCER_CALLBACK_VERIFIED', '0'),
    ('GROCER_LOGGING_VERIFIED', '0'), ('GROCER_SINGLE_PROCESS', '0'),
    ('WEB_CONCURRENCY', '2'), ('LIVE_CHECKOUT_ENABLED', 'true'),
    ('GROCER_REGISTERED_CALLBACK_URL', 'https://other.test/oauth/callback'),
    ('GROQ_API_KEY', ''), ('GROQ_API_KEY', '   ')])
def test_missing_prerequisite_fails_closed(key, value):
    config = settings()
    config[key] = value
    with pytest.raises(ValueError):
        create_production_app(config)


def test_missing_groq_key_fails_closed():
    config = settings()
    del config['GROQ_API_KEY']
    with pytest.raises(ValueError):
        create_production_app(config)


def test_production_webhook_uses_interpreter_and_does_not_fall_back_to_swiggy(local_test_dsn, monkeypatch):
    from urllib.error import HTTPError

    from app.conversation import GROQ_URL

    called = []
    sent = []

    def fake_open(_self, request, timeout):
        called.append(request.full_url)
        if request.full_url == GROQ_URL:
            raise HTTPError(GROQ_URL, 503, 'down', {}, None)
        raise AssertionError('Swiggy must not be called when Groq fails')

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    client = TestClient(create_production_app(settings(local_test_dsn), outbound=sent.append))
    update = {'update_id': randbits(62), 'message': {'from': {'id': 123},
              'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    response = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update)
    assert response.status_code == 200
    assert called == [GROQ_URL]
    assert len(sent) == 1
    assert 'could not understand' in sent[0]['text'].lower()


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


def test_production_lifespan_purges_expired_inbox_rows_best_effort(local_test_dsn):
    import psycopg

    expired_id = randbits(62)
    recent_id = randbits(62)
    with psycopg.connect(local_test_dsn) as connection:
        connection.execute(
            "INSERT INTO grocer_telegram_inbox (update_id, state, created_at) "
            "VALUES (%s, 'sent', now() - interval '25 hours'), (%s, 'sent', now() - interval '1 hour')",
            (expired_id, recent_id),
        )
    with TestClient(create_production_app(settings(local_test_dsn), outbound=lambda _: None)):
        pass
    with psycopg.connect(local_test_dsn) as connection:
        rows = {
            row[0] for row in connection.execute(
                'SELECT update_id FROM grocer_telegram_inbox WHERE update_id = ANY(%s)',
                ([expired_id, recent_id],),
            ).fetchall()
        }
    assert expired_id not in rows
    assert recent_id in rows


def test_production_lifespan_survives_unavailable_database():
    with TestClient(create_production_app(settings('dbname=unused'), outbound=lambda _: None)) as client:
        assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'bad'}, json={}).status_code == 403


def test_production_shares_one_db_connection_and_closes_resources(monkeypatch):
    from app.db import SharedConnection
    from app.http_pool import HTTPS_POOL

    created_dbs = []
    closed_dbs = []
    closed_pools = []

    orig_init = SharedConnection.__init__
    orig_close = SharedConnection.close
    orig_pool_close = HTTPS_POOL.close_all

    def tracked_init(self, dsn):
        orig_init(self, dsn)
        created_dbs.append(self)

    def tracked_close(self):
        closed_dbs.append(self)
        return orig_close(self)

    def tracked_pool_close():
        closed_pools.append(True)
        return orig_pool_close()

    monkeypatch.setattr(SharedConnection, '__init__', tracked_init)
    monkeypatch.setattr(SharedConnection, 'close', tracked_close)
    monkeypatch.setattr(HTTPS_POOL, 'close_all', tracked_pool_close)

    with TestClient(create_production_app(settings('dbname=unused'), outbound=lambda _: None)):
        pass

    assert len(created_dbs) == 1
    assert closed_dbs == created_dbs
    assert len(closed_pools) == 1
