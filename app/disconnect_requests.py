"""One-use, short-lived confirmations bound to an encrypted connection snapshot."""

import secrets
import threading
import time


class DisconnectRequests:
    def __init__(self):
        self._lock = threading.Lock()
        self._current = None

    def begin(self, snapshot, update_id, *, local_replay=False):
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        with self._lock:
            current = self._current
            if (local_replay and current is not None and type(update_id) is int and update_id >= 0
                    and current[3] == update_id and current[1] == snapshot and time.monotonic() < current[0]):
                return current[2]
            if current is not None:
                current[4].cancel()
            token = 'd_' + secrets.token_urlsafe(24)
            timer = threading.Timer(600, self._expire, args=(token,))
            timer.daemon = True
            self._current = (time.monotonic() + 600, snapshot, token, update_id, timer)
            try:
                timer.start()
            except (RuntimeError, OSError):
                self._current = None
                raise
            return token

    def _expire(self, token):
        with self._lock:
            if self._current is not None and self._current[2] == token:
                self._current = None

    def consume(self, token):
        with self._lock:
            current = self._current
            if current is None or current[2] != token:
                return None
            self._current = None
            current[4].cancel()
            if time.monotonic() >= current[0]:
                return None
            return current[1]
