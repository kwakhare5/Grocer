from secrets import randbits

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.connections import ConfirmedConnections, PendingConnection, PendingConnections
from app.telegram_webhook import TelegramInbox, create_app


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


@pytest.mark.parametrize('callback_data', ['c_unknown', 'd_unknown'])
def test_connect_and_disconnect_callbacks_do_not_send_parallel_empty_ack(local_test_dsn, capsys, callback_data):
    user = randbits(52) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    store.save(user, PendingConnection('synthetic', None, expires_at=2000000000))
    sent = []
    client = TestClient(create_app('secret', PendingConnections(user), store,
                                   inbox=TelegramInbox(local_test_dsn), outbound=sent.append))
    callback = {
        'update_id': randbits(62),
        'callback_query': {
            'id': 'toast-qid',
            'from': {'id': user},
            'message': {'chat': {'id': user, 'type': 'private'}},
            'data': callback_data,
        },
    }
    resp = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=callback)
    assert resp.status_code == 200
    assert len(sent) == 1
    assert sent[0]['method'] == 'answerCallbackQuery'
    assert sent[0].get('show_alert') is True
    out = capsys.readouterr().out
    assert 'event=timing stage=webhook kind=callback ok=True ' in out
    assert 'ack_ms=' not in out


def test_legacy_address_callback_without_inbox_returns_toast_only(local_test_dsn):
    user = randbits(52) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    client = TestClient(create_app('secret', PendingConnections(user), store))
    callback = {
        'update_id': randbits(62),
        'callback_query': {
            'id': 'legacy-qid',
            'from': {'id': user},
            'message': {'chat': {'id': user, 'type': 'private'}},
            'data': 'a_unknown',
        },
    }
    resp = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=callback)
    assert resp.status_code == 200
    body = resp.json()
    assert body['method'] == 'answerCallbackQuery'
    assert body['show_alert'] is True


@pytest.mark.parametrize('callback_data', ['cx_d_expired', 'nav_unknown'])
def test_instant_cancel_and_unknown_nav_skip_parallel_empty_ack(local_test_dsn, callback_data):
    from app.telegram_webhook import TelegramInbox

    user = 87654328
    sent = []
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    inbox = TelegramInbox(local_test_dsn)
    client = TestClient(create_app('secret', PendingConnections(user), store, inbox=inbox, outbound=sent.append))
    callback = {
        'update_id': randbits(62),
        'callback_query': {
            'id': 'toast-qid',
            'from': {'id': user},
            'message': {'chat': {'id': user, 'type': 'private'}},
            'data': callback_data,
        },
    }
    resp = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=callback)
    assert resp.status_code == 200
    assert len(sent) == 1
    assert sent[0]['method'] == 'answerCallbackQuery'
    assert sent[0]['show_alert'] is True


def test_webhook_rejects_oversized_body_with_413():
    store = ConfirmedConnections('dbname=unused', Fernet.generate_key(), 123)
    client = TestClient(create_app('synthetic-secret', PendingConnections(123), store))
    oversized = b'{' + b'a' * 262_144 + b'}'
    resp = client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'synthetic-secret', 'Content-Type': 'application/json'},
        content=oversized,
    )
    assert resp.status_code == 413


def test_webhook_catches_http_exception_and_returns_503(local_test_dsn):
    import http.client

    user = randbits(52) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    store.save(user, PendingConnection('synthetic', None, expires_at=2000000000))

    def broken_send(_action):
        raise http.client.RemoteDisconnected('closed')

    client = TestClient(create_app('secret', PendingConnections(user), store,
                                   inbox=TelegramInbox(local_test_dsn), outbound=broken_send))
    resp = client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json={'update_id': randbits(62), 'message': {'from': {'id': user}, 'chat': {'id': user, 'type': 'private'}, 'text': '/unknown'}},
    )
    assert resp.status_code == 503


def test_disconnect_command_is_case_insensitive_and_cancel_acks(local_test_dsn):
    user = randbits(52) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    store.save(user, PendingConnection('synthetic', None, expires_at=2000000000))
    sent = []
    client = TestClient(create_app('secret', PendingConnections(user), store,
                                   inbox=TelegramInbox(local_test_dsn), outbound=sent.append))
    msg = {'update_id': randbits(62), 'message': {'from': {'id': user}, 'chat': {'id': user, 'type': 'private'}, 'text': '/Disconnect'}}
    resp = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=msg)
    assert resp.status_code == 200
    assert sent[0]['text'] == 'Disconnect your Swiggy account?'

    sent.clear()
    cb = {
        'update_id': randbits(62),
        'callback_query': {
            'id': 'cx-qid',
            'from': {'id': user},
            'message': {'chat': {'id': user, 'type': 'private'}},
            'data': 'cx_expired',
        },
    }
    resp2 = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=cb)
    assert resp2.status_code == 200
    assert any(a['method'] == 'answerCallbackQuery' for a in sent)


def test_format_telegram_html_caps_final_output_at_4096():
    from app.telegram_webhook import format_telegram_html

    raw = '\n'.join(['- ' + ('<&>' * 40) for _ in range(80)])
    formatted = format_telegram_html(raw)
    assert len(formatted) <= 4096
    assert formatted.endswith('…(truncated)')
