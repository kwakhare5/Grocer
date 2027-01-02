from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from app.connections import PendingConnection, PendingConnections
from app.local_signin import create_handoff, create_local_app, parse_token_response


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

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, offline)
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

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, offline)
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


def test_hosted_synthetic_flow_is_gated_and_browser_bound():
    from app.connections import PendingConnection

    with pytest.raises(ValueError):
        create_local_app('client', 'https://example.test/oauth/callback')
    def synthetic_exchange(*args):
        return PendingConnection('synthetic-access', 'synthetic-refresh')
    app = create_local_app('client', 'https://example.test/oauth/callback', PendingConnections(123), 'ExampleBot', hosted_synthetic=True, token_exchange=synthetic_exchange)
    browser = TestClient(app, base_url='https://example.test', follow_redirects=False)
    other = TestClient(app, base_url='https://example.test', follow_redirects=False)
    started = browser.get('/connect/start')
    assert 'Secure' in started.headers['set-cookie']
    state = parse_qs(urlsplit(started.headers['location']).query)['state'][0]
    assert other.get('/oauth/callback', params={'state': state, 'code': 'test'}).status_code == 400
    result = browser.get('/oauth/callback', params={'state': state, 'code': 'test'})
    assert result.status_code == 200
    assert 'https://t.me/ExampleBot?start=' in result.text
    assert 'synthetic-access' not in result.text
    assert browser.get('/oauth/callback', params={'state': state, 'code': 'test'}).status_code == 400


def test_exchange_and_refresh_disable_retries_and_reject_oversized_response(monkeypatch):
    import email.message

    from app.http_pool import HTTPS_POOL, HttpResponse, ResponseTooLargeError
    from app.local_signin import exchange_code, refresh_token

    seen = []

    def fake_request(url, *, method='POST', body=None, headers=None, timeout=15, max_bytes=1048576, idempotent=False):
        seen.append((url, method, timeout, max_bytes, idempotent))
        return HttpResponse(
            status=200,
            headers=email.message.Message(),
            body=b'{"access_token":"a","refresh_token":"r","token_type":"Bearer","expires_in":3600}',
        )

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    exchange_code('cid', 'https://example.test/cb', 'code-1', 'ver-1')
    refresh_token('ref-1')
    assert seen == [
        ('https://mcp.swiggy.com/auth/token', 'POST', 8, 65536, False),
        ('https://mcp.swiggy.com/auth/token', 'POST', 8, 65536, False),
    ]

    def too_large(*_args, **_kwargs):
        raise ResponseTooLargeError('too big')

    monkeypatch.setattr(HTTPS_POOL, 'request', too_large)
    with pytest.raises(ValueError, match='Token response too large'):
        exchange_code('cid', 'https://example.test/cb', 'code-1', 'ver-1')
    with pytest.raises(ValueError, match='Token response too large'):
        refresh_token('ref-1')


def test_connect_start_returns_429_when_attempts_capped(monkeypatch):
    from app.local_signin import SignInAttempts

    def capped(_self):
        raise ValueError('Too many pending sign-in attempts')

    monkeypatch.setattr(SignInAttempts, 'start_bound', capped)
    client = TestClient(create_local_app('synthetic-client', 'http://localhost:8765/oauth/callback', PendingConnections(123), 'ExampleBot'))
    resp = client.get('/connect/start', follow_redirects=False)
    assert resp.status_code == 429


def test_callback_escapes_handoff_url_and_matches_delete_cookie_attrs(monkeypatch):
    import app.local_signin as signin

    def synthetic_exchange(*_args):
        return PendingConnection('synthetic-access', 'synthetic-refresh')

    monkeypatch.setattr(signin, 'create_handoff', lambda *_args: 'https://t.me/ExampleBot?start=abc&x="quoted"')
    app = create_local_app(
        'client',
        'https://example.test/oauth/callback',
        PendingConnections(123),
        'ExampleBot',
        hosted_synthetic=True,
        token_exchange=synthetic_exchange,
    )
    browser = TestClient(app, base_url='https://example.test', follow_redirects=False)
    started = browser.get('/connect/start')
    state = parse_qs(urlsplit(started.headers['location']).query)['state'][0]
    result = browser.get('/oauth/callback', params={'state': state, 'code': 'test'})
    assert result.status_code == 200
    assert 'href="https://t.me/ExampleBot?start=abc&amp;x=&quot;quoted&quot;"' in result.text
    set_cookie = result.headers['set-cookie']
    assert 'HttpOnly' in set_cookie
    assert 'SameSite=lax' in set_cookie
    assert 'Secure' in set_cookie
    assert 'Path=/oauth/callback' in set_cookie
