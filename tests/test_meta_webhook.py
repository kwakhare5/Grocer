import hashlib
import hmac

from fastapi.testclient import TestClient

from app.main import app


def test_meta_verification_requires_the_correct_token(monkeypatch):
    monkeypatch.setenv('WHATSAPP_VERIFY_TOKEN', 'local-token')
    client = TestClient(app)
    response = client.get('/api/whatsapp/webhook', params={
        'hub.mode': 'subscribe', 'hub.verify_token': 'local-token', 'hub.challenge': '12345',
    })
    assert response.status_code == 200
    assert response.text == '12345'
    response = client.get('/api/whatsapp/webhook', params={
        'hub.mode': 'subscribe', 'hub.verify_token': 'incorrect', 'hub.challenge': '12345',
    })
    assert response.status_code == 403
    response = client.get('/api/whatsapp/webhook', params={
        'hub.mode': 'invalid', 'hub.verify_token': 'local-token', 'hub.challenge': '12345',
    })
    assert response.status_code == 403


def test_signed_events_are_acknowledged_and_invalid_signatures_rejected(monkeypatch):
    monkeypatch.setenv('WHATSAPP_APP_SECRET', 'local-secret')
    client = TestClient(app)
    body = b'{"object":"whatsapp_business_account","entry":[]}'
    digest = hmac.new(b'local-secret', body, hashlib.sha256).hexdigest()
    path = '/api/whatsapp/webhook'
    assert client.post(path, content=body, headers={'X-Hub-Signature-256': 'sha256=' + digest}).status_code == 200
    assert client.post(path, content=body, headers={'X-Hub-Signature-256': 'sha256=' + '0' * 64}).status_code == 403
    assert client.post(path, content=body).status_code == 403
    assert client.post(path, content=body + b' ', headers={'X-Hub-Signature-256': 'sha256=' + digest}).status_code == 403
    assert client.post(path, content=b'x' * 1_048_577).status_code == 413


def test_missing_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv('WHATSAPP_VERIFY_TOKEN', raising=False)
    monkeypatch.delenv('WHATSAPP_APP_SECRET', raising=False)
    client = TestClient(app)
    assert client.get('/api/whatsapp/webhook', params={
        'hub.mode': 'subscribe', 'hub.verify_token': '', 'hub.challenge': '12345',
    }).status_code == 503
    assert client.post('/api/whatsapp/webhook', content=b'{}').status_code == 503
