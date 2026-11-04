from concurrent.futures import ThreadPoolExecutor
from secrets import randbits

import psycopg
import pytest

from app.telegram_inbox import TelegramInbox


def _insert_at(dsn, update_id, hours_ago):
    with psycopg.connect(dsn) as connection:
        connection.execute(
            "INSERT INTO grocer_telegram_inbox (update_id, state, created_at) "
            "VALUES (%s, 'sent', now() - make_interval(hours => %s))",
            (update_id, hours_ago),
        )


def _exists(dsn, update_id):
    with psycopg.connect(dsn) as connection:
        return connection.execute(
            'SELECT 1 FROM grocer_telegram_inbox WHERE update_id = %s',
            (update_id,),
        ).fetchone() is not None


def test_claim_is_durable_and_single_winner(local_test_dsn):
    update_id = randbits(62)
    inbox = TelegramInbox(local_test_dsn)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: inbox.claim(update_id), range(8)))
    assert results.count(True) == 1
    assert TelegramInbox(local_test_dsn).claim(update_id) is False


def test_sending_is_recorded_before_external_action_and_never_reclaimed(local_test_dsn):
    update_id = randbits(62)
    inbox = TelegramInbox(local_test_dsn)
    assert inbox.claim(update_id)
    assert inbox.begin_send(update_id)
    assert not TelegramInbox(local_test_dsn).begin_send(update_id)
    assert not TelegramInbox(local_test_dsn).claim(update_id)
    assert inbox.mark_sent(update_id)
    assert not inbox.begin_send(update_id)


def test_purge_expired_removes_only_rows_older_than_24_hours(local_test_dsn):
    expired_id = randbits(62)
    recent_id = randbits(62)
    _insert_at(local_test_dsn, expired_id, 25)
    _insert_at(local_test_dsn, recent_id, 23)
    deleted = TelegramInbox(local_test_dsn).purge_expired()
    assert deleted >= 1
    assert not _exists(local_test_dsn, expired_id)
    assert _exists(local_test_dsn, recent_id)


@pytest.mark.parametrize('hours', [0, -1, True, '24', 24.0])
def test_purge_expired_rejects_invalid_retention(local_test_dsn, hours):
    with pytest.raises(ValueError):
        TelegramInbox(local_test_dsn).purge_expired(hours)


def test_claim_purges_once_per_hour_and_ignores_purge_errors(local_test_dsn, monkeypatch):
    first_expired = randbits(62)
    second_expired = randbits(62)
    _insert_at(local_test_dsn, first_expired, 25)
    inbox = TelegramInbox(local_test_dsn)
    assert inbox.claim(randbits(62)) is True
    assert not _exists(local_test_dsn, first_expired)

    _insert_at(local_test_dsn, second_expired, 25)
    assert inbox.claim(randbits(62)) is True
    assert _exists(local_test_dsn, second_expired)

    failing_inbox = TelegramInbox(local_test_dsn)

    def boom(older_than_hours=24):
        raise psycopg.OperationalError('transient purge failure')

    monkeypatch.setattr(failing_inbox, 'purge_expired', boom)
    new_update = randbits(62)
    assert failing_inbox.claim(new_update) is True
    assert _exists(local_test_dsn, new_update)

