import pytest

from app.pending_connection import PendingConnection, PendingConnections


def test_handoff_link_contains_only_the_opaque_reference():
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    assert pending.handoff_url('ExampleBot', reference) == f'https://t.me/ExampleBot?start={reference}'
    assert 'synthetic-credential' not in pending.handoff_url('ExampleBot', reference)


@pytest.mark.parametrize('username', ['bad/pathbot', 'bad?bot', 'person', 'x' * 33 + 'bot'])
def test_handoff_rejects_invalid_bot_username(username):
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    with pytest.raises(ValueError):
        pending.handoff_url(username, reference)


def test_handoff_rejects_unknown_and_expired_reference(monkeypatch):
    now = [1.0]
    monkeypatch.setattr('app.pending_connection.time.monotonic', lambda: now[0])
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    with pytest.raises(ValueError):
        pending.handoff_url('ExampleBot', 'unknown')
    now[0] = 601.0
    with pytest.raises(ValueError):
        pending.handoff_url('ExampleBot', reference)


def test_handoff_rejects_superseded_reference():
    pending = PendingConnections(123)
    old = pending.add(PendingConnection('old', None))
    pending.mark_confirmed(2)
    with pytest.raises(ValueError):
        pending.handoff_url('ExampleBot', old)
