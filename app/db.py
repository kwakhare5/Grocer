"""Thread-safe single reusable psycopg connection (zero extra dependencies)."""

import threading

import psycopg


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
