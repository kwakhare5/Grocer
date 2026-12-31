from fastapi.testclient import TestClient

from app.website import app


def test_landing_page_and_unavailable_sign_in():
    client = TestClient(app)
    page = client.get('/')
    assert page.status_code == 200
    assert 'Connect Swiggy' in page.text
    assert 'privacy' in page.text.lower()
    assert 'terms' in page.text.lower()

    response = client.post('/connect')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Swiggy sign-in is not available yet.'}


def test_privacy_and_terms_pages():
    client = TestClient(app)
    privacy = client.get('/privacy')
    assert privacy.status_code == 200
    assert 'Privacy Policy' in privacy.text
    assert '/disconnect' in privacy.text

    terms = client.get('/terms')
    assert terms.status_code == 200
    assert 'Terms of Service' in terms.text
