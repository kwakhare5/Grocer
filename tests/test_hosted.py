from fastapi.testclient import TestClient

from app.hosted import create_app


def test_hosted_boundaries_fail_closed():
    client = TestClient(create_app('synthetic-secret'))
    assert client.get('/').status_code == 200
    assert client.get('/static/connect.js').status_code == 200
    assert client.post('/connect').status_code == 503
    assert client.post('/telegram/webhook', json={}).status_code == 403
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json={}).status_code == 503
