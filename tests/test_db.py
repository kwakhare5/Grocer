import psycopg
import pytest

from app.db import SharedConnection


def test_reuses_one_connection_and_reconnects_on_read(local_test_dsn, monkeypatch):
    connect_calls = []
    real_connect = psycopg.connect

    def counting_connect(*args, **kwargs):
        connect_calls.append(True)
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(psycopg, 'connect', counting_connect)
    db = SharedConnection(local_test_dsn)
    try:
        assert db.run(lambda conn: conn.execute('SELECT 1').fetchone()[0], retry_read=True) == 1
        assert db.run(lambda conn: conn.execute('SELECT 2').fetchone()[0], retry_read=True) == 2
        assert len(connect_calls) == 1

        # Simulate idle/dropped connection; next read reconnects cleanly.
        db._conn.close()
        assert db.run(lambda conn: conn.execute('SELECT 3').fetchone()[0], retry_read=True) == 3
        assert len(connect_calls) == 2
    finally:
        db.close()


def test_write_does_not_retry_on_operational_error(local_test_dsn):
    db = SharedConnection(local_test_dsn)
    attempts = []
    try:
        def failing_write(_conn):
            attempts.append(True)
            raise psycopg.OperationalError('connection dropped mid-write')

        with pytest.raises(psycopg.OperationalError):
            db.run(failing_write, retry_read=False)
        assert len(attempts) == 1
        assert db._conn is None
    finally:
        db.close()
