from urllib.error import URLError

import pytest

from app.telegram_polling import ReplyPlanner, telegram_call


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


def test_network_failure_is_not_reported_as_success(monkeypatch):
    def fail(*args, **kwargs):
        raise URLError('offline')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', fail)
    with pytest.raises(URLError):
        telegram_call('synthetic-token', 'sendMessage', {'chat_id': 123, 'text': 'hello'})
