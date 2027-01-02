import weakref
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.connections import PendingConnection, PendingConnections


def issue_button(pending, reference):
    return pending.begin_confirmation({'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}})


def test_confirmation_from_allowed_user_consumes_connection_once():
    pending = PendingConnections(allowed_user_id=123)
    credential = PendingConnection(access_token='synthetic-credential', refresh_token=None)
    reference = pending.add(credential)
    reference = issue_button(pending, reference)
    update = {'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}
    assert pending.confirm(update) is credential
    assert pending.confirm(update) is None


def test_wrong_sender_or_text_cannot_consume_pending_connection():
    pending = PendingConnections(allowed_user_id=123)
    credential = PendingConnection(access_token='synthetic-credential', refresh_token=None)
    reference = pending.add(credential)
    reference = issue_button(pending, reference)
    assert pending.confirm({'message': {'from': {'id': 123}, 'text': reference}}) is None
    assert pending.confirm({'callback_query': {'from': {'id': 456}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}) is None
    assert pending.confirm({'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}) is credential


def test_expired_credential_is_released_on_next_access():
    import time

    pending = PendingConnections(allowed_user_id=123, lifetime_seconds=0.05)
    credential = PendingConnection(access_token='synthetic-credential', refresh_token=None)
    observed = weakref.ref(credential)
    reference = pending.add(credential)
    del credential
    time.sleep(0.08)
    assert pending.confirm({'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}) is None
    assert observed() is None


def test_restart_loses_pending_connection():
    first = PendingConnections(allowed_user_id=123)
    reference = first.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    restarted = PendingConnections(allowed_user_id=123)
    assert restarted.confirm({'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}) is None


def test_expired_connection_is_rejected_even_if_cleanup_is_delayed(monkeypatch):
    now = [1.0]
    monkeypatch.setattr('app.connections.time.monotonic', lambda: now[0])
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    now[0] = 601.0
    assert pending.confirm({'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}) is None


def test_parallel_confirmation_returns_credentials_only_once():
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    reference = issue_button(pending, reference)
    update = {'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(pending.confirm, [update, update]))
    assert sum(result is not None for result in results) == 1


def test_pending_connections_are_bounded_and_prune_expired_first(monkeypatch):
    now = [1.0]
    monkeypatch.setattr('app.connections.time.monotonic', lambda: now[0])
    pending = PendingConnections(allowed_user_id=123, lifetime_seconds=60)
    for idx in range(100):
        pending.add(PendingConnection(access_token=f'tok-{idx}', refresh_token=None))
    with pytest.raises(ValueError, match='Too many pending connections'):
        pending.add(PendingConnection(access_token='overflow', refresh_token=None))
    now[0] = 62.0
    reference = pending.add(PendingConnection(access_token='fresh', refresh_token=None))
    assert isinstance(reference, str)


def test_start_reference_cannot_confirm_until_a_button_is_issued():
    pending = PendingConnections(allowed_user_id=123)
    reference = pending.add(PendingConnection(access_token='synthetic-credential', refresh_token=None))
    update = {'callback_query': {'from': {'id': 123}, 'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': reference}}
    assert pending.confirm(update) is None
    start = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
    button = pending.begin_confirmation(start)
    assert button is not None and button != reference
    assert pending.begin_confirmation(start) is None
    with pytest.raises(ValueError):
        pending.handoff_url('ExampleBot', reference)
    update['callback_query']['data'] = button
    assert pending.confirm(update) is not None


def test_superseded_handoff_does_not_issue_button():
    pending = PendingConnections(123)
    old = pending.add(PendingConnection('old', None))
    pending.mark_confirmed(2)
    update = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + old}}
    assert pending.begin_confirmation(update) is None
