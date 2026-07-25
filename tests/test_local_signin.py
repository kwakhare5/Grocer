from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.local_signin import create_handoff, create_local_app, parse_token_response
from app.pending_connection import PendingConnections


def test_local_landing_enables_sign_in_only_when_handoff_is_configured():
    disabled = TestClient(create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback'))
    assert disabled.post('/connect').status_code == 503
    assert disabled.get('/connect/start', follow_redirects=False).status_code == 503
    configured = TestClient(create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback', PendingConnections(123), 'ExampleBot'))
    assert configured.get('/').status_code == 200
    assert configured.get('/static/connect.js').status_code == 200
    assert configured.post('/connect').status_code == 204


def test_callback_rejects_another_browser_without_consuming_the_attempt():
    app = create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback', PendingConnections(123), 'ExampleBot')
    browser = TestClient(app, follow_redirects=False)
    other = TestClient(app, follow_redirects=False)
    started = browser.get('/connect/start')
    assert started.status_code == 303
    assert 'HttpOnly' in started.headers['set-cookie']
    assert 'SameSite=lax' in started.headers['set-cookie']
    assert started.headers['cache-control'] == 'no-store'
    state = parse_qs(urlsplit(started.headers['location']).query)['state'][0]
    assert other.get('/oauth/callback', params={'state': state, 'code': 'synthetic'}).status_code == 400
    assert browser.get('/oauth/callback', params={'state': state, 'error': 'access_denied'}).status_code == 400


def test_duplicate_state_does_not_consume_the_valid_attempt(monkeypatch):
    def offline(*_args, **_kwargs):
        raise URLError('offline')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', offline)
    app = create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback', PendingConnections(123), 'ExampleBot')
    browser = TestClient(app, follow_redirects=False)
    started = browser.get('/connect/start')
    state = parse_qs(urlsplit(started.headers['location']).query)['state'][0]
    assert browser.get('/oauth/callback', params=[('state', state), ('state', state), ('code', 'synthetic')]).status_code == 400
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'synthetic'}).status_code == 503
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'synthetic'}).status_code == 400


def test_provider_network_failure_does_not_create_connection(monkeypatch):
    def offline(*_args, **_kwargs):
        raise URLError('offline')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', offline)
    app = create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback', PendingConnections(123), 'ExampleBot')
    browser = TestClient(app, follow_redirects=False)
    started = browser.get('/connect/start')
    state = parse_qs(urlsplit(started.headers['location']).query)['state'][0]
    failed = browser.get('/oauth/callback', params={'state': state, 'code': 'synthetic'})
    assert failed.status_code == 503
    assert 'synthetic' not in failed.text
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'synthetic'}).status_code == 400


def test_provider_token_response_preserves_expiry():
    raw = b'{"access_token":"synthetic-access","refresh_token":"synthetic-refresh","token_type":"Bearer","expires_in":3600}'
    token = parse_token_response(raw, now=1000)
    assert token.access_token == 'synthetic-access'
    assert token.refresh_token == 'synthetic-refresh'
    assert token.expires_at == 4600


@pytest.mark.parametrize('raw', [b'{}', b'{"success":false}', b'{"access_token":"x","refresh_token":"y","token_type":"Bearer","expires_in":true}', b'x' * 65537], ids=['missing', 'failure', 'invalid-expiry', 'oversized'])
def test_invalid_provider_response_is_rejected(raw):
    with pytest.raises(ValueError):
        parse_token_response(raw, now=1000)


def test_handoff_contains_no_credential_values():
    token = parse_token_response(b'{"access_token":"synthetic-access","refresh_token":"synthetic-refresh","token_type":"Bearer","expires_in":3600}', now=1000)
    pending = PendingConnections(123)
    url = create_handoff(token, pending, 'ExampleBot')
    assert url.startswith('https://t.me/ExampleBot?start=')
    assert 'synthetic-access' not in url
    assert 'synthetic-refresh' not in url
