from pathlib import Path
from secrets import randbits

import psycopg
import pytest

from app.checkout_attempts import CheckoutAttempts

_MIGRATION = Path(__file__).resolve().parent.parent / 'migrations' / '003_checkout_attempts.sql'
_FP_A = 'a' * 64
_FP_B = 'b' * 64


@pytest.fixture
def attempts_schema(local_test_dsn):
    sql = _MIGRATION.read_text(encoding='utf-8')
    with psycopg.connect(local_test_dsn) as conn:
        exists = conn.execute(
            "SELECT to_regclass('public.grocer_checkout_attempts')"
        ).fetchone()[0]
        if exists is None:
            conn.execute(sql)
            conn.commit()
    return local_test_dsn


def test_acquire_blocks_duplicate_active_attempts_and_survives_restart(attempts_schema):
    user_id = randbits(31) + 1
    store_1 = CheckoutAttempts(attempts_schema)

    first = store_1.acquire(user_id, _FP_A, 14550)
    assert first is not None
    assert first.status == 'dispatched'
    assert first.swiggy_order_id is None
    assert first.paas_id is None

    # Second concurrent/repeat acquire is blocked atomically.
    assert store_1.acquire(user_id, _FP_B, 20000) is None

    # Record opaque provider IDs and mark uncertain.
    assert store_1.record_refs(first.attempt_id, paas_id='paas-opaque-1') is True
    assert store_1.mark_status(first.attempt_id, 'uncertain', swiggy_order_id='ord-opaque-1') is True

    # Simulate process restart with a fresh store instance.
    store_2 = CheckoutAttempts(attempts_schema)
    active = store_2.get_active(user_id)
    assert active is not None
    assert active.attempt_id == first.attempt_id
    assert active.status == 'uncertain'
    assert active.swiggy_order_id == 'ord-opaque-1'
    assert active.paas_id == 'paas-opaque-1'
    assert store_2.acquire(user_id, _FP_B, 20000) is None

    # Transition to confirmed unlocks the next attempt.
    assert store_2.mark_status(first.attempt_id, 'confirmed') is True
    assert store_2.get_active(user_id) is None
    assert store_2.mark_status(first.attempt_id, 'failed') is False

    second = store_2.acquire(user_id, _FP_B, 25000)
    assert second is not None
    assert second.attempt_id != first.attempt_id
    assert store_2.mark_status(second.attempt_id, 'failed') is True


def test_purge_deletes_only_old_terminal_rows_and_preserves_uncertain(attempts_schema):
    user_done = randbits(31) + 1
    user_uncertain = randbits(31) + 1
    store = CheckoutAttempts(attempts_schema)

    done_attempt = store.acquire(user_done, _FP_A, 10000)
    assert store.mark_status(done_attempt.attempt_id, 'confirmed') is True
    uncertain_attempt = store.acquire(user_uncertain, _FP_B, 12000)
    assert store.mark_status(uncertain_attempt.attempt_id, 'uncertain') is True

    with psycopg.connect(attempts_schema) as conn:
        conn.execute(
            "UPDATE grocer_checkout_attempts SET updated_at = now() - interval '25 hours' "
            'WHERE attempt_id IN (%s, %s)',
            (done_attempt.attempt_id, uncertain_attempt.attempt_id),
        )
        conn.commit()

    deleted = store.purge_expired_terminal(older_than_hours=24)
    assert deleted >= 1

    with psycopg.connect(attempts_schema) as conn:
        remaining = conn.execute(
            'SELECT status FROM grocer_checkout_attempts WHERE attempt_id IN (%s, %s)',
            (done_attempt.attempt_id, uncertain_attempt.attempt_id),
        ).fetchall()
    assert remaining == [('uncertain',)]


def test_validation_and_schema_contain_no_pii_columns(attempts_schema):
    store = CheckoutAttempts(attempts_schema)
    with pytest.raises(ValueError):
        store.acquire(1, 'not-a-sha256', 100)
    with pytest.raises(ValueError):
        store.acquire(1, _FP_A, -1)
    with pytest.raises(ValueError):
        store.purge_expired_terminal(older_than_hours=0)

    with psycopg.connect(attempts_schema) as conn:
        cols = {
            row[0]
            for row in conn.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'grocer_checkout_attempts'"
            ).fetchall()
        }
    assert cols == {
        'attempt_id',
        'telegram_user_id',
        'cart_fingerprint',
        'amount_paise',
        'status',
        'swiggy_order_id',
        'paas_id',
        'created_at',
        'updated_at',
    }


def _insert_old_confirmed(dsn, user_id, fingerprint):
    store = CheckoutAttempts(dsn)
    attempt = store.acquire(user_id, fingerprint, 10000)
    assert attempt is not None
    assert store.mark_status(attempt.attempt_id, 'confirmed') is True
    with psycopg.connect(dsn) as conn:
        conn.execute(
            "UPDATE grocer_checkout_attempts SET updated_at = now() - interval '25 hours' "
            'WHERE attempt_id = %s',
            (attempt.attempt_id,),
        )
        conn.commit()
    return attempt.attempt_id


def _attempt_exists(dsn, attempt_id):
    with psycopg.connect(dsn) as conn:
        return conn.execute(
            'SELECT 1 FROM grocer_checkout_attempts WHERE attempt_id = %s',
            (attempt_id,),
        ).fetchone() is not None


def test_acquire_does_not_purge_and_maybe_purge_async_is_safe(attempts_schema, monkeypatch):
    import threading

    first_old = _insert_old_confirmed(attempts_schema, randbits(31) + 1, _FP_A)
    store = CheckoutAttempts(attempts_schema)

    active = store.acquire(randbits(31) + 1, _FP_B, 15000)
    assert active is not None
    assert _attempt_exists(attempts_schema, first_old)
    assert store.mark_status(active.attempt_id, 'failed') is True

    thread = store.maybe_purge_async()
    assert thread is not None
    assert thread.daemon is True
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert not _attempt_exists(attempts_schema, first_old)

    second_old = _insert_old_confirmed(attempts_schema, randbits(31) + 1, _FP_A)
    assert store.maybe_purge_async() is None
    assert _attempt_exists(attempts_schema, second_old)

    thread_errors = []
    orig_hook = threading.excepthook
    monkeypatch.setattr(threading, 'excepthook', thread_errors.append)
    try:
        failing_store = CheckoutAttempts(attempts_schema)

        def boom(older_than_hours=24, *, isolated=False):
            raise psycopg.OperationalError('transient checkout purge failure')

        monkeypatch.setattr(failing_store, 'purge_expired_terminal', boom)
        t_fail = failing_store.maybe_purge_async()
        assert t_fail is not None and t_fail.daemon is True
        t_fail.join(timeout=5)
        assert not t_fail.is_alive()
    finally:
        monkeypatch.setattr(threading, 'excepthook', orig_hook)
    assert thread_errors == []


def test_checkout_maybe_purge_async_rolls_back_on_thread_start_failure(attempts_schema, monkeypatch):
    import threading

    store = CheckoutAttempts(attempts_schema)
    orig_thread = threading.Thread

    class FailStartThread:
        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            raise RuntimeError('cannot start thread')

    monkeypatch.setattr(threading, 'Thread', FailStartThread)
    assert store.maybe_purge_async() is None
    monkeypatch.setattr(threading, 'Thread', orig_thread)
    t = store.maybe_purge_async()
    assert t is not None and t.daemon is True
    t.join(timeout=5)
    assert not t.is_alive()
