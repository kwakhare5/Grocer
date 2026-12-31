"""Durable update claims; callers must commit a send marker before sending."""

import psycopg

from app.db import AsyncPurger, SharedConnection

DEFAULT_RETENTION_HOURS = 24
PURGE_INTERVAL_SECONDS = 3600


class TelegramInbox:
    def __init__(self, dsn):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        self._dsn = dsn
        self._db = SharedConnection(dsn)
        self._purger = AsyncPurger(
            lambda: self.purge_expired(isolated=True),
            interval_seconds=PURGE_INTERVAL_SECONDS,
        )

    @staticmethod
    def _validate(update_id):
        if type(update_id) is not int or not 0 <= update_id <= 9223372036854775807:
            raise ValueError('Invalid update ID')

    def purge_expired(self, older_than_hours=DEFAULT_RETENTION_HOURS, *, isolated=False):
        if type(older_than_hours) is not int or older_than_hours <= 0:
            raise ValueError('Retention window must be a positive whole number of hours')
        runner = self._db.run_isolated if isolated else self._db.run
        deleted = runner(lambda conn: conn.execute(
            'DELETE FROM grocer_telegram_inbox WHERE created_at < now() - make_interval(hours => %s)',
            (older_than_hours,),
        ).rowcount)
        self._purger.mark_ran()
        return deleted

    def _maybe_purge(self):
        import time

        now = time.monotonic()
        with self._purger._lock:
            if self._purger._last_run is not None and (now - self._purger._last_run) < PURGE_INTERVAL_SECONDS:
                return
            self._purger._last_run = now
        try:
            self.purge_expired()
        except (psycopg.Error, OSError):
            return

    def maybe_purge_async(self):
        return self._purger.trigger()

    def claim_for_send(self, update_id):
        self._validate(update_id)
        row = self._db.run(lambda conn: conn.execute(
            "INSERT INTO grocer_telegram_inbox (update_id, state) VALUES (%s, 'sending') "
            'ON CONFLICT DO NOTHING RETURNING update_id', (update_id,),
        ).fetchone())
        return row is not None

    def claim(self, update_id):
        self._validate(update_id)
        row = self._db.run(lambda conn: conn.execute(
            "INSERT INTO grocer_telegram_inbox (update_id, state) VALUES (%s, 'claimed') "
            'ON CONFLICT DO NOTHING RETURNING update_id', (update_id,),
        ).fetchone())
        self._maybe_purge()
        return row is not None

    def _transition(self, update_id, old, new):
        self._validate(update_id)
        row = self._db.run(lambda conn: conn.execute(
            'UPDATE grocer_telegram_inbox SET state = %s WHERE update_id = %s AND state = %s RETURNING update_id',
            (new, update_id, old),
        ).fetchone())
        return row is not None

    def begin_send(self, update_id):
        return self._transition(update_id, 'claimed', 'sending')

    def mark_sent(self, update_id):
        return self._transition(update_id, 'sending', 'sent')
