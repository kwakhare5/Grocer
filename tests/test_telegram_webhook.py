import pytest
from fastapi.testclient import TestClient

from app.telegram_webhook import create_app


def test_webhook_rejects_missing_or_incorrect_secret():
    client = TestClient(create_app('synthetic-secret'))
    assert client.post('/telegram/webhook', json={}).status_code == 403
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'wrong'}, json={}).status_code == 403


def test_correct_secret_still_fails_closed_until_handler_is_ready():
    client = TestClient(create_app('synthetic-secret'))
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret'}, json={}).status_code == 503


@pytest.mark.parametrize('secret', ['', 'invalid secret', 'é'])
def test_invalid_secret_cannot_start_webhook(secret):
    with pytest.raises(ValueError):
        create_app(secret)
