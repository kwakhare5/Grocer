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


def test_synthetic_hosted_signin_is_bound_and_one_use():
    from urllib.parse import parse_qs, urlsplit

    from app.pending_connection import PendingConnection

    def exchange(*args):
        return PendingConnection('synthetic-access', 'synthetic-refresh')

    app = create_app('synthetic-secret', database_url='dbname=unused',
                     encryption_key=Fernet.generate_key(), allowed_user_id=123,
                     synthetic_signin=True, client_id='synthetic-client',
                     redirect_uri='https://example.test/oauth/callback',
                     bot_username='ExampleBot', token_exchange=exchange)
    browser = TestClient(app, base_url='https://example.test', follow_redirects=False)
    other = TestClient(app, base_url='https://example.test', follow_redirects=False)
    start = browser.get('/connect/start')
    assert 'Secure' in start.headers['set-cookie']
    state = parse_qs(urlsplit(start.headers['location']).query)['state'][0]
    params = {'state': state, 'code': 'synthetic-code'}
    assert other.get('/oauth/callback', params=params).status_code == 400
    result = browser.get('/oauth/callback', params=params)
    assert result.status_code == 200
    assert 'https://t.me/ExampleBot?start=' in result.text
    assert 'synthetic-access' not in result.text
    assert browser.get('/oauth/callback', params=params).status_code == 400
    assert browser.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json={}).status_code == 503


def test_synthetic_hosted_signin_rejects_incomplete_configuration():
    with pytest.raises(ValueError):
        create_app('synthetic-secret', synthetic_signin=True)
    with pytest.raises(ValueError):
        create_app('synthetic-secret', client_id='unused')


def test_real_hosted_mode_requires_verified_configuration():
    config = {'database_url': 'dbname=unused', 'encryption_key': Fernet.generate_key(),
              'allowed_user_id': 123, 'client_id': 'client',
              'redirect_uri': 'https://example.test/oauth/callback', 'bot_username': 'ExampleBot'}
    with pytest.raises(ValueError):
        create_app('synthetic-secret', real_signin=True, **config)


def test_real_hosted_signin_exchanges_only_on_verified_origin(monkeypatch):
    from io import BytesIO
    from urllib.parse import parse_qs, urlsplit

    calls = []
    def fake_open(_self, request, timeout):
        calls.append((request.full_url, timeout))
        return BytesIO(b'{"access_token":"access","refresh_token":"refresh","token_type":"Bearer","expires_in":3600}')
    monkeypatch.setattr('urllib.request.OpenerDirector.open', fake_open)
    from app.local_signin import create_local_app, exchange_code
    from app.pending_connection import PendingConnections

    app = create_local_app('client', 'https://example.test/oauth/callback',
                           PendingConnections(123), 'ExampleBot',
                           hosted_synthetic=True, token_exchange=exchange_code)
    browser = TestClient(app, base_url='https://example.test', follow_redirects=False)
    assert browser.get('http://example.test/connect/start').status_code == 400
    assert browser.get('https://other.test/connect/start').status_code == 400
    start = browser.get('/connect/start')
    assert 'Secure' in start.headers['set-cookie']
    state = parse_qs(urlsplit(start.headers['location']).query)['state'][0]
    assert browser.get('https://other.test/oauth/callback', params={'state': state, 'code': 'code'}).status_code == 400
    assert not calls
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'code'}).status_code == 200
    assert calls == [('https://mcp.swiggy.com/auth/token', 8)]
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'code'}).status_code == 400


def test_real_hosted_signin_fails_closed_even_when_verified():
    with pytest.raises(ValueError, match='not enabled'):
        create_app('synthetic-secret', database_url='dbname=unused',
                   encryption_key=Fernet.generate_key(), allowed_user_id=123,
                   client_id='client', redirect_uri='https://example.test/oauth/callback',
                   bot_username='ExampleBot', real_signin=True,
                   callback_verified=True, hosted_logging_verified=True)
