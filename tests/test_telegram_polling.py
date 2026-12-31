from urllib.error import HTTPError, URLError

import pytest

from app.http_pool import HTTPS_POOL, HttpResponse, ResponseTooLargeError
from app.telegram_polling import NoRedirect, ReplyPlanner, telegram_call


def test_allowed_private_message_gets_one_reply():
    planner = ReplyPlanner(123)
    update = {'update_id': 1, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    assert planner.reply_for(update) == (123, 'Message received.')


def test_duplicate_update_is_not_replied_to_twice():
    planner = ReplyPlanner(123)
    update = {'update_id': 1, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    assert planner.reply_for(update) is not None
    assert planner.reply_for(update) is None


def test_duplicate_update_after_restart_is_not_replied_to_twice(tmp_path):
    update = {'update_id': 1, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    checkpoint = tmp_path / 'updates'
    assert ReplyPlanner(123, checkpoint).reply_for(update) is not None
    assert ReplyPlanner(123, checkpoint).reply_for(update) is None


def test_incomplete_checkpoint_fails_closed(tmp_path):
    checkpoint = tmp_path / 'updates'
    checkpoint.write_text('12', encoding='ascii')
    with pytest.raises(ValueError):
        ReplyPlanner(123, checkpoint)


def test_checkpoint_write_failure_prevents_reply(tmp_path):
    planner = ReplyPlanner(123, tmp_path / 'missing' / 'updates')
    update = {'update_id': 1, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    with pytest.raises(OSError):
        planner.reply_for(update)


@pytest.mark.parametrize('sender,chat_id,chat_type', [(456, 123, 'private'), (123, 456, 'private'), (123, 123, 'group'), (True, 1, 'private')])
def test_only_selected_user_in_private_chat_gets_reply(sender, chat_id, chat_type):
    planner = ReplyPlanner(1 if sender is True else 123)
    update = {'update_id': 1, 'message': {'from': {'id': sender}, 'chat': {'id': chat_id, 'type': chat_type}, 'text': 'milk'}}
    assert planner.reply_for(update) is None


def test_invalid_update_id_fails_closed():
    planner = ReplyPlanner(123)
    update = {'update_id': -5, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': 'milk'}}
    assert planner.reply_for(update) is None


def test_network_failure_is_not_reported_as_success(monkeypatch, capsys):
    def fail(*args, **kwargs):
        raise URLError('offline')

    monkeypatch.setattr(HTTPS_POOL, 'request', fail)
    with pytest.raises(URLError):
        telegram_call('secret-token-xyz', 'sendMessage', {'chat_id': 987654321, 'text': 'private milk note'})
    out = capsys.readouterr().out
    assert 'event=timing stage=telegram method=sendMessage ok=False ms=' in out
    assert 'err=URLError' in out
    assert 'secret-token-xyz' not in out
    assert '987654321' not in out
    assert 'private milk note' not in out


@pytest.mark.parametrize(
    'method,expected_timeout,expected_idempotent',
    [
        ('answerCallbackQuery', 3, False),
        ('sendMessage', 15, False),
        ('getUpdates', 40, True),
        ('getMe', 15, False),
    ],
)
def test_telegram_call_uses_pool_defaults_and_logs_timing(monkeypatch, capsys, method, expected_timeout, expected_idempotent):
    seen = {}

    def fake_request(url, **kwargs):
        seen['url'] = url
        seen['kwargs'] = kwargs
        return HttpResponse(status=200, headers={}, body=b'{"ok": true, "result": {"done": true}}')

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    result = telegram_call('tok-123', method, {'chat_id': 42, 'text': 'hello'})
    assert result == {'done': True}
    assert seen['url'] == f'https://api.telegram.org/bottok-123/{method}'
    assert seen['kwargs']['method'] == 'POST'
    assert seen['kwargs']['timeout'] == expected_timeout
    assert seen['kwargs']['idempotent'] is expected_idempotent
    out = capsys.readouterr().out
    assert f'event=timing stage=telegram method={method} ok=True ms=' in out
    assert 'tok-123' not in out
    assert 'hello' not in out
    assert '42' not in out


def test_telegram_call_respects_explicit_timeout(monkeypatch):
    seen = {}

    def fake_request(url, **kwargs):
        seen['timeout'] = kwargs['timeout']
        return HttpResponse(status=200, headers={}, body=b'{"ok": true, "result": null}')

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    assert telegram_call('tok', 'sendMessage', {'chat_id': 1, 'text': 'hi'}, timeout=7) is None
    assert seen['timeout'] == 7


def test_telegram_call_rejects_oversized_response_as_value_error(monkeypatch, capsys):
    def fake_request(url, **kwargs):
        raise ResponseTooLargeError('Response too large')

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    with pytest.raises(ValueError, match='too large'):
        telegram_call('tok-big', 'sendMessage', {'chat_id': 1, 'text': 'hi'})
    out = capsys.readouterr().out
    assert 'event=timing stage=telegram method=sendMessage ok=False ms=' in out
    assert 'err=ResponseTooLargeError' in out
    assert 'tok-big' not in out


def test_telegram_call_logs_http_status_and_rejects_ok_false(monkeypatch, capsys):
    def fail_http(url, **kwargs):
        raise HTTPError(url, 400, 'Bad Request', {}, None)

    monkeypatch.setattr(HTTPS_POOL, 'request', fail_http)
    with pytest.raises(HTTPError):
        telegram_call('tok-400', 'answerCallbackQuery', {'callback_query_id': 'qid-secret'})
    out = capsys.readouterr().out
    assert 'event=timing stage=telegram method=answerCallbackQuery ok=False ms=' in out
    assert 'err=400' in out
    assert 'tok-400' not in out
    assert 'qid-secret' not in out

    def fake_not_ok(url, **kwargs):
        return HttpResponse(status=200, headers={}, body=b'{"ok": false, "description": "boom"}')

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_not_ok)
    with pytest.raises(ValueError, match='Telegram request failed'):
        telegram_call('tok-400', 'sendMessage', {'chat_id': 1, 'text': 'hi'})


def test_no_redirect_remains_exported():
    assert NoRedirect().redirect_request(None, None, 302, 'Found', {}, 'https://example.test') is None
