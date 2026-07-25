from fastapi.testclient import TestClient

from app.website import app


def test_landing_page_and_unavailable_sign_in():
    client = TestClient(app)
    page = client.get('/')
    assert page.status_code == 200
    assert 'Connect Swiggy' in page.text
    response = client.post('/connect')
    assert response.status_code == 503
    assert response.json() == {'detail': 'Swiggy sign-in is not available yet.'}
