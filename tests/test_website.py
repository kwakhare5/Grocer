from fastapi.testclient import TestClient

from app.website import app


def test_landing_page_and_unavailable_sign_in():
    client = TestClient(app)
    page = client.get('/')
    assert page.status_code == 200
    assert 'Connect Swiggy' in page.text
    assert 'How it works' in page.text
    assert 'Safe by default.' in page.text
    assert 'FAQ' in page.text
    assert 'Ordering paused' not in page.text
    assert 'coming soon' not in page.text.lower()
    assert 'Numeric Telegram update IDs' not in page.text  # short copy on landing page
    assert 'address and order prompts stay in memory only' in page.text.lower()
    assert 'snapshots are also wiped after 24 hours' not in page.text.lower()

    response = client.post('/connect')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Swiggy sign-in is not available yet.'}


def test_privacy_and_terms_pages():
    client = TestClient(app)
    privacy = client.get('/privacy')
    assert privacy.status_code == 200
    assert 'Privacy Policy' in privacy.text
    assert '/disconnect' in privacy.text
    assert 'Numeric Telegram update IDs' in privacy.text
    assert 'in server memory only for up to 10 minutes' in privacy.text
    assert 'delivery address or order snapshots only while needed' not in privacy.text

    terms = client.get('/terms')
    assert terms.status_code == 200
    assert 'Terms of Service' in terms.text
    assert 'Swiggy is the source of truth' in terms.text
