from urllib.parse import parse_qs, urlparse

import httpx
from fastapi.testclient import TestClient

from app.main import app, create_app


def test_sign_in_is_unavailable_until_configured():
    response = TestClient(app).get('/connect/start')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Swiggy sign-in is not available yet.'}


def test_configured_sign_in_redirects_to_swiggy_with_pkce(monkeypatch):
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'test-client')
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'https://example.test/oauth/callback')
    monkeypatch.setenv('SWIGGY_OAUTH_ENABLED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_LOGGING_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_PENDING_CLEANUP_VERIFIED', 'true')
    monkeypatch.setenv('DATABASE_URL', 'host=127.0.0.1 dbname=unused sslmode=verify-full')
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
    response = TestClient(app).get('/connect/start', follow_redirects=False)
    assert response.status_code == 303
    url = urlparse(response.headers['location'])
    query = parse_qs(url.query)
    assert (url.scheme, url.netloc, url.path) == ('https', 'mcp.swiggy.com', '/auth/authorize')
    assert query['client_id'] == ['test-client']
    assert query['redirect_uri'] == ['https://example.test/oauth/callback']
    assert query['code_challenge_method'] == ['S256']
    assert query['code_challenge'][0] and query['state'][0]
    assert 'HttpOnly' in response.headers['set-cookie']


def test_callback_rejects_unrecognized_state():
    response = TestClient(app).get('/oauth/callback?state=unknown&code=synthetic')
    assert response.status_code == 400
    assert 'synthetic' not in response.text


def test_failed_exchange_consumes_attempt(monkeypatch):
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'test-client')
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'https://example.test/oauth/callback')
    monkeypatch.setenv('SWIGGY_OAUTH_ENABLED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_LOGGING_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_PENDING_CLEANUP_VERIFIED', 'true')
    monkeypatch.setenv('DATABASE_URL', 'host=127.0.0.1 dbname=unused sslmode=verify-full')
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')

    def unreachable(request):
        raise httpx.ConnectError('synthetic boundary failure', request=request)

    with TestClient(create_app(transport=httpx.MockTransport(unreachable)),
                    base_url='https://testserver', follow_redirects=False) as client:
        start = client.get('/connect/start')
        state = parse_qs(urlparse(start.headers['location']).query)['state'][0]
        first = client.get('/oauth/callback', params={'state': state, 'code': 'synthetic-code'})
        assert first.status_code == 503
        assert 'synthetic-code' not in first.text
        second = client.get('/oauth/callback', params={'state': state, 'code': 'synthetic-code'})
        assert second.status_code == 400


def test_callback_rejects_another_browser_and_duplicate_state(monkeypatch):
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'test-client')
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'https://example.test/oauth/callback')
    monkeypatch.setenv('SWIGGY_OAUTH_ENABLED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_LOGGING_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_PENDING_CLEANUP_VERIFIED', 'true')
    monkeypatch.setenv('DATABASE_URL', 'host=127.0.0.1 dbname=unused sslmode=verify-full')
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
    app_under_test = create_app()
    with TestClient(app_under_test, base_url='https://testserver', follow_redirects=False) as browser:
        state = parse_qs(urlparse(browser.get('/connect/start').headers['location']).query)['state'][0]
        with TestClient(app_under_test, base_url='https://testserver') as other:
            assert other.get('/oauth/callback', params={'state': state, 'code': 'x'}).status_code == 400
        duplicate = [('state', state), ('state', state), ('code', 'x')]
        assert browser.get('/oauth/callback', params=duplicate).status_code == 400


def test_sign_in_stays_off_when_callback_logging_is_unverified(monkeypatch):
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'test-client')
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'https://example.test/oauth/callback')
    monkeypatch.setenv('SWIGGY_OAUTH_ENABLED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_PENDING_CLEANUP_VERIFIED', 'true')
    monkeypatch.setenv('DATABASE_URL', 'host=127.0.0.1 dbname=unused sslmode=verify-full')
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
    monkeypatch.delenv('SWIGGY_CALLBACK_LOGGING_VERIFIED', raising=False)
    monkeypatch.delenv('SWIGGY_CALLBACK_LOGGING_RISK_ACCEPTED', raising=False)
    assert TestClient(create_app(), follow_redirects=False).get('/connect/start').status_code == 503


def test_local_app_allows_registered_loopback_callback(monkeypatch):
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'test-client')
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'http://localhost:8765/oauth/callback')
    monkeypatch.setenv('SWIGGY_OAUTH_ENABLED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_CALLBACK_LOGGING_VERIFIED', 'true')
    monkeypatch.setenv('SWIGGY_PENDING_CLEANUP_VERIFIED', 'true')
    monkeypatch.setenv('DATABASE_URL', 'host=127.0.0.1 dbname=unused sslmode=verify-full')
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=')
    local = TestClient(create_app(local=True), follow_redirects=False)
    assert local.get('/connect/start').status_code == 303
    monkeypatch.setenv('SWIGGY_REDIRECT_URI', 'http://example.test:8765/oauth/callback')
    assert local.get('/connect/start').status_code == 503
