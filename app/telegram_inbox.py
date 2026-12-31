"""Durable update claims; callers must commit a send marker before sending."""

import threading
import time

import psycopg

from app.db import SharedConnection

DEFAULT_RETENTION_HOURS = 24
PURGE_INTERVAL_SECONDS = 3600


class TelegramInbox:
    def __init__(self, dsn):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        self._dsn = dsn
        self._db = SharedConnection(dsn)
        self._purge_lock = threading.Lock()
        self._last_purge = None
        self._purge_running = False

    @staticmethod
    def _validate(update_id):
        if type(update_id) is not int or not 0 <= update_id <= 9223372036854775807:
            raise ValueError('Invalid update ID')

    def purge_expired(self, older_than_hours=DEFAULT_RETENTION_HOURS):
        if type(older_than_hours) is not int or older_than_hours <= 0:
            raise ValueError('Retention window must be a positive whole number of hours')
        deleted = self._db.run(lambda conn: conn.execute(
            'DELETE FROM grocer_telegram_inbox WHERE created_at < now() - make_interval(hours => %s)',
            (older_than_hours,),
        ).rowcount)
        with self._purge_lock:
            self._last_purge = time.monotonic()
        return deleted

    def _maybe_purge(self):
        now = time.monotonic()
        with self._purge_lock:
            if self._last_purge is not None and (now - self._last_purge) < PURGE_INTERVAL_SECONDS:
                return
            self._last_purge = now
        try:
            self.purge_expired()
        except (psycopg.Error, OSError):
            return

    def _run_purge_safe(self):
        try:
            self.purge_expired()
        except (psycopg.Error, OSError):
            return
        finally:
            with self._purge_lock:
                self._purge_running = False

    def maybe_purge_async(self):
        now = time.monotonic()
        with self._purge_lock:
            if self._purge_running:
                return None
            if self._last_purge is not None and (now - self._last_purge) < PURGE_INTERVAL_SECONDS:
                return None
            self._last_purge = now
            self._purge_running = True
        thread = threading.Thread(target=self._run_purge_safe, daemon=True)
        thread.start()
        return thread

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
