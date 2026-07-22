import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.main import create_app


def test_whatsapp_webhook_checks_meta_signature(monkeypatch):
    secret = 'synthetic-app-secret'
    monkeypatch.setenv('META_APP_SECRET', secret)
    payload = b'{"object":"whatsapp_business_account","entry":[]}'
    signature = 'sha256=' + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    client = TestClient(create_app())
    assert client.post('/webhook', content=payload).status_code == 401
    assert client.post('/webhook', content=payload, headers={'X-Hub-Signature-256': 'sha256=wrong'}).status_code == 401
    assert client.post('/webhook', content=payload, headers={'X-Hub-Signature-256': signature}).status_code == 200


def test_meta_verification_requires_the_configured_token(monkeypatch):
    monkeypatch.setenv('META_VERIFY_TOKEN', 'synthetic-verification-token')
    client = TestClient(create_app())
    params = {'hub.mode': 'subscribe', 'hub.verify_token': 'wrong', 'hub.challenge': '12345'}
    assert client.get('/webhook', params=params).status_code == 403
    params['hub.verify_token'] = 'synthetic-verification-token'
    response = client.get('/webhook', params=params)
    assert response.status_code == 200
    assert response.text == '12345'


def test_signed_delivery_status_is_acknowledged(monkeypatch):
    monkeypatch.setenv('META_APP_SECRET', 'synthetic-app-secret')
    monkeypatch.setenv('META_PHONE_NUMBER_ID', 'synthetic-phone-id')
    payload = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
        'field': 'messages', 'value': {'metadata': {'phone_number_id': 'synthetic-phone-id'},
                                      'statuses': [{'id': 'synthetic-id', 'status': 'sent'}]},
    }]}]}
    body = json.dumps(payload).encode()
    signature = 'sha256=' + hmac.new(b'synthetic-app-secret', body, hashlib.sha256).hexdigest()
    assert TestClient(create_app()).post('/webhook', content=body,
                                        headers={'X-Hub-Signature-256': signature}).status_code == 200
