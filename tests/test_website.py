from fastapi.testclient import TestClient

from app.website import SECURITY_HEADERS, app, create_website


def _assert_security_headers(response):
    for key, value in SECURITY_HEADERS.items():
        assert response.headers.get(key) == value, f'missing or mismatched {key}'


def test_landing_page_and_unavailable_sign_in():
    client = TestClient(app)
    page = client.get('/')
    assert page.status_code == 200
    _assert_security_headers(page)
    assert page.headers.get('cache-control') == 'no-store'
    assert 'Connect Swiggy' in page.text
    assert 'single-user pilot' in page.text.lower()
    assert 'live ordering is turned off' in page.text.lower()
    assert 'privacy' in page.text.lower()
    assert 'terms' in page.text.lower()

    response = client.post('/connect')
    assert response.status_code == 503
    _assert_security_headers(response)
    assert response.headers.get('cache-control') == 'no-store'
    assert response.json() == {'detail': 'Swiggy sign-in is not available yet.'}


def test_privacy_and_terms_pages():
    client = TestClient(app)
    privacy = client.get('/privacy')
    assert privacy.status_code == 200
    _assert_security_headers(privacy)
    assert privacy.headers.get('cache-control') == 'no-store'
    assert 'Privacy Policy' in privacy.text
    assert '/disconnect' in privacy.text
    for term in ('Groq', 'Neon', 'Render', 'Vercel', 'cart check code', 'order reference'):
        assert term in privacy.text

    terms = client.get('/terms')
    assert terms.status_code == 200
    _assert_security_headers(terms)
    assert terms.headers.get('cache-control') == 'no-store'
    assert 'Terms of Service' in terms.text
    assert 'single-user pilot' in terms.text.lower()


def test_health_favicon_and_static_headers():
    client = TestClient(app)
    health = client.get('/health')
    assert health.status_code == 200
    assert health.json() == {'ok': True}
    assert health.headers.get('cache-control') == 'no-store'
    _assert_security_headers(health)

    favicon = client.get('/favicon.ico')
    assert favicon.status_code == 200
    assert len(favicon.content) > 0
    _assert_security_headers(favicon)

    static = client.get('/static/logo.svg')
    assert static.status_code == 200
    _assert_security_headers(static)


def test_connect_enabled_returns_204():
    client = TestClient(create_website(connect_enabled=True))
    response = client.post('/connect')
    assert response.status_code == 204
    assert response.headers.get('cache-control') == 'no-store'
    _assert_security_headers(response)
