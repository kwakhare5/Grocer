"""Thread-safe single reusable psycopg connection and async purge helper."""

import threading
import time

import psycopg


class AsyncPurger:
    def __init__(self, target, *, interval_seconds=3600):
        self._target = target
        self._interval = interval_seconds
        self._lock = threading.Lock()
        self._last_run = None
        self._running = False

    def mark_ran(self):
        with self._lock:
            self._last_run = time.monotonic()

    def _run_safe(self, run_started_at, prev_last_run):
        failed = False
        try:
            self._target()
        except (psycopg.Error, OSError):
            failed = True
            return
        finally:
            with self._lock:
                self._running = False
                if failed and self._last_run == run_started_at:
                    self._last_run = prev_last_run

    def trigger(self):
        now = time.monotonic()
        with self._lock:
            if self._running:
                return None
            if self._last_run is not None and (now - self._last_run) < self._interval:
                return None
            prev_last_run = self._last_run
            self._last_run = now
            self._running = True
        try:
            thread = threading.Thread(target=self._run_safe, args=(now, prev_last_run), daemon=True)
            thread.start()
        except (RuntimeError, OSError):
            with self._lock:
                self._running = False
                self._last_run = prev_last_run
            return None
        return thread


class SharedConnection:
    def __init__(self, dsn):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        self._dsn = dsn
        self._lock = threading.Lock()
        self._conn = None

    def _get_or_open(self):
        if self._conn is None or self._conn.closed or self._conn.broken:
            self._conn = psycopg.connect(
                self._dsn,
                connect_timeout=3,
                options='-c statement_timeout=5000',
            )
        return self._conn

    def _drop(self):
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except psycopg.Error:
                pass

    def close(self):
        with self._lock:
            self._drop()

    def run(self, fn, *, retry_read=False):
        attempts = 2 if retry_read else 1
        with self._lock:
            for attempt in range(attempts):
                try:
                    conn = self._get_or_open()
                    result = fn(conn)
                    conn.commit()
                    return result
                except (psycopg.OperationalError, psycopg.InterfaceError):
                    self._drop()
                    if attempt + 1 >= attempts:
                        raise
                except Exception:
                    if self._conn is not None and not self._conn.closed:
                        try:
                            self._conn.rollback()
                        except psycopg.Error:
                            self._drop()
                    raise

    def run_isolated(self, fn):
        """Run a background statement on a short-lived connection without holding the shared lock."""
        with psycopg.connect(
            self._dsn,
            connect_timeout=3,
            options='-c statement_timeout=5000',
        ) as conn:
            result = fn(conn)
            conn.commit()
            return result
