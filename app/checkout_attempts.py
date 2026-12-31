"""Persistent non-PII checkout attempt locks to block duplicate orders across restarts."""

import re
import secrets
import threading
import time
from dataclasses import dataclass

import psycopg

from app.db import SharedConnection

DEFAULT_RETENTION_HOURS = 24
PURGE_INTERVAL_SECONDS = 3600
_FINGERPRINT_RE = re.compile(r'^[0-9a-f]{64}$')
_ACTIVE_STATUSES = ('dispatched', 'uncertain')
_TERMINAL_STATUSES = ('confirmed', 'failed')


@dataclass(frozen=True)
class CheckoutAttempt:
    attempt_id: str
    telegram_user_id: int
    cart_fingerprint: str
    amount_paise: int
    status: str
    swiggy_order_id: str | None
    paas_id: str | None


def _validate_user(user_id):
    if isinstance(user_id, bool) or type(user_id) is not int or user_id <= 0:
        raise ValueError('Invalid Telegram user ID')


def _validate_opaque(value, field_name):
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f'Invalid {field_name}')
    cleaned = value.strip()
    if not 1 <= len(cleaned) <= 128 or not cleaned.isprintable():
        raise ValueError(f'Invalid {field_name}')
    return cleaned


def _row_to_attempt(row):
    if row is None:
        return None
    return CheckoutAttempt(
        attempt_id=row[0],
        telegram_user_id=row[1],
        cart_fingerprint=row[2],
        amount_paise=row[3],
        status=row[4],
        swiggy_order_id=row[5],
        paas_id=row[6],
    )


class CheckoutAttempts:
    def __init__(self, dsn):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        self._dsn = dsn
        self._db = SharedConnection(dsn)
        self._purge_lock = threading.Lock()
        self._last_purge = None
        self._purge_running = False

    def get_active(self, user_id):
        _validate_user(user_id)
        row = self._db.run(
            lambda conn: conn.execute(
                'SELECT attempt_id, telegram_user_id, cart_fingerprint, amount_paise, '
                'status, swiggy_order_id, paas_id '
                'FROM grocer_checkout_attempts '
                "WHERE telegram_user_id = %s AND status IN ('dispatched', 'uncertain') "
                'LIMIT 1',
                (user_id,),
            ).fetchone(),
            retry_read=True,
        )
        return _row_to_attempt(row)

    def acquire(self, user_id, cart_fingerprint, amount_paise):
        """Atomically insert a dispatched lock row; returns CheckoutAttempt or None if one is active."""
        _validate_user(user_id)
        if not isinstance(cart_fingerprint, str) or not _FINGERPRINT_RE.fullmatch(cart_fingerprint):
            raise ValueError('Invalid cart check code')
        if isinstance(amount_paise, bool) or type(amount_paise) is not int or amount_paise < 0:
            raise ValueError('Invalid amount in paise')
        attempt_id = 'chk_' + secrets.token_urlsafe(16)
        row = self._db.run(lambda conn: conn.execute(
            'INSERT INTO grocer_checkout_attempts '
            '(attempt_id, telegram_user_id, cart_fingerprint, amount_paise, status) '
            "VALUES (%s, %s, %s, %s, 'dispatched') "
            'ON CONFLICT (telegram_user_id) WHERE status IN (\'dispatched\', \'uncertain\') DO NOTHING '
            'RETURNING attempt_id, telegram_user_id, cart_fingerprint, amount_paise, '
            'status, swiggy_order_id, paas_id',
            (attempt_id, user_id, cart_fingerprint, amount_paise),
        ).fetchone())
        return _row_to_attempt(row)

    def record_refs(self, attempt_id, *, swiggy_order_id=None, paas_id=None):
        """Attach opaque Swiggy order/paas IDs to an active attempt without changing lock state."""
        order_id = _validate_opaque(swiggy_order_id, 'Swiggy order ID')
        paas = _validate_opaque(paas_id, 'paas ID')
        if order_id is None and paas is None:
            return False
        row = self._db.run(lambda conn: conn.execute(
            'UPDATE grocer_checkout_attempts '
            'SET swiggy_order_id = COALESCE(%s, swiggy_order_id), '
            '    paas_id = COALESCE(%s, paas_id), '
            '    updated_at = now() '
            "WHERE attempt_id = %s AND status IN ('dispatched', 'uncertain') "
            'RETURNING attempt_id',
            (order_id, paas, attempt_id),
        ).fetchone())
        return row is not None

    def mark_status(self, attempt_id, new_status, *, swiggy_order_id=None, paas_id=None):
        """Transition an active lock row to uncertain, confirmed, or failed."""
        if new_status not in ('uncertain', 'confirmed', 'failed'):
            raise ValueError('Invalid checkout attempt status')
        order_id = _validate_opaque(swiggy_order_id, 'Swiggy order ID')
        paas = _validate_opaque(paas_id, 'paas ID')
        row = self._db.run(lambda conn: conn.execute(
            'UPDATE grocer_checkout_attempts '
            'SET status = %s, '
            '    swiggy_order_id = COALESCE(%s, swiggy_order_id), '
            '    paas_id = COALESCE(%s, paas_id), '
            '    updated_at = now() '
            "WHERE attempt_id = %s AND status IN ('dispatched', 'uncertain') "
            'RETURNING attempt_id',
            (new_status, order_id, paas, attempt_id),
        ).fetchone())
        return row is not None

    def purge_expired_terminal(self, older_than_hours=DEFAULT_RETENTION_HOURS):
        """Purge only terminal (confirmed/failed) rows older than retention; never purge active locks."""
        if isinstance(older_than_hours, bool) or type(older_than_hours) is not int or older_than_hours <= 0:
            raise ValueError('Retention window must be a positive whole number of hours')
        deleted = self._db.run(lambda conn: conn.execute(
            'DELETE FROM grocer_checkout_attempts '
            "WHERE status IN ('confirmed', 'failed') "
            'AND updated_at < now() - make_interval(hours => %s)',
            (older_than_hours,),
        ).rowcount)
        with self._purge_lock:
            self._last_purge = time.monotonic()
        return deleted

    def _run_purge_safe(self):
        try:
            self.purge_expired_terminal()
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
