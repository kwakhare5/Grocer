"""Single-process sign-in attempt handling for local synthetic tests only."""

import base64
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode, urlsplit


class SignInAttempts:
    def __init__(self, client_id, redirect_uri, *, hosted_synthetic=False, lifetime_seconds=600):
        if not client_id or not redirect_uri:
            raise ValueError('Client ID and redirect URI are required')
        if type(lifetime_seconds) not in (int, float) or not 0 < lifetime_seconds <= 600:
            raise ValueError('Sign-in lifetime must be between zero and ten minutes')
        parsed = urlsplit(redirect_uri)
        port = parsed.port
        local = parsed.scheme == 'http' and parsed.hostname in ('localhost', '127.0.0.1') and port is not None
        hosted = hosted_synthetic is True and parsed.scheme == 'https' and parsed.hostname not in (None, 'localhost', '127.0.0.1')
        allowed_paths = ('/', '/oauth/callback') if hosted else ('/oauth/callback',)
        if (not (local or hosted)
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in allowed_paths or parsed.query or parsed.fragment
                ):
            raise ValueError('Only a local test callback is supported')
        self._client_id = client_id
        self._redirect_uri = redirect_uri
        self._lifetime = lifetime_seconds
        self._attempts = {}
        self._lock = threading.Lock()

    def _expire(self, state):
        with self._lock:
            self._attempts.pop(state, None)

    def start_bound(self):
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        browser = secrets.token_urlsafe(32)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
        with self._lock:
            now = time.monotonic()
            expired = [key for key, value in self._attempts.items() if value[0] <= now]
            for key in expired:
                self._attempts.pop(key)[3].cancel()
            if len(self._attempts) >= 100:
                raise ValueError('Too many pending sign-in attempts')
            timer = threading.Timer(self._lifetime, self._expire, args=(state,))
            timer.daemon = True
            self._attempts[state] = (now + self._lifetime, verifier, browser, timer)
            try:
                timer.start()
            except (RuntimeError, OSError):
                self._attempts.pop(state, None)
                raise
        query = urlencode({'response_type': 'code', 'client_id': self._client_id,
                           'redirect_uri': self._redirect_uri, 'state': state,
                           'code_challenge': challenge, 'code_challenge_method': 'S256', 'scope': 'mcp:tools'})
        return 'https://mcp.swiggy.com/auth/authorize?' + query, browser

    def consume_bound(self, state, browser):
        if not isinstance(state, str) or not state.isascii() or not isinstance(browser, str) or not browser.isascii():
            return None
        with self._lock:
            attempt = self._attempts.get(state)
            if attempt is None:
                return None
            if attempt[0] <= time.monotonic():
                self._attempts.pop(state)[3].cancel()
                return None
            if not secrets.compare_digest(attempt[2], browser):
                return None
            self._attempts.pop(state)[3].cancel()
            return attempt[1]
