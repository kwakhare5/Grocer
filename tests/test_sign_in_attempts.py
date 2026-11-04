import base64
import hashlib
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest

from app.sign_in_attempts import SignInAttempts


def test_new_attempt_uses_one_time_state_and_pkce():
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    url, browser = attempts.start_bound()
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert (parts.scheme, parts.netloc, parts.path) == ('https', 'mcp.swiggy.com', '/auth/authorize')
    assert query['client_id'] == ['test-client']
    assert query['redirect_uri'] == ['http://localhost:8765/oauth/callback']
    assert query['code_challenge_method'] == ['S256']
    assert query['scope'] == ['mcp:tools']
    assert len(query['state'][0]) >= 32
    verifier = attempts.consume_bound(query['state'][0], browser)
    assert verifier is not None
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).decode('ascii').rstrip('=')
    assert query['code_challenge'] == [challenge]
    assert attempts.consume_bound(query['state'][0], browser) is None


def test_expired_and_unknown_state_are_rejected(monkeypatch):
    now = [100.0]
    monkeypatch.setattr('app.sign_in_attempts.time.monotonic', lambda: now[0])
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    url, browser = attempts.start_bound()
    state = parse_qs(urlsplit(url).query)['state'][0]
    assert attempts.consume_bound('unknown', browser) is None
    now[0] = 700.0
    assert attempts.consume_bound(state, browser) is None
    assert attempts.consume_bound(state, browser) is None


def test_parallel_callback_attempts_can_consume_state_only_once():
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    url, browser = attempts.start_bound()
    state = parse_qs(urlsplit(url).query)['state'][0]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda s: attempts.consume_bound(s, browser), [state, state]))
    assert sum(result is not None for result in results) == 1
    assert attempts.consume_bound(state, browser) is None


def test_sign_in_state_is_bound_to_the_initiating_browser():
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    url, browser = attempts.start_bound()
    state = parse_qs(urlsplit(url).query)['state'][0]
    assert attempts.consume_bound(state, 'wrong-browser') is None
    assert attempts.consume_bound(state, browser) is not None
    assert attempts.consume_bound(state, browser) is None


@pytest.mark.parametrize('redirect', ['https://example.test/oauth/callback', 'http://localhost.evil.test/oauth/callback', 'http://localhost:8765/oauth/callback?code=x'])
def test_local_helper_rejects_nonlocal_or_ambiguous_redirects(redirect):
    with pytest.raises(ValueError):
        SignInAttempts('test-client', redirect)


def test_hosted_callback_rejects_nonnumeric_port_at_configuration():
    with pytest.raises(ValueError):
        SignInAttempts('test-client', 'https://example.test:bad/oauth/callback', hosted_synthetic=True)


def test_timer_evicts_expired_attempt_without_new_sign_in():
    import time

    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback', lifetime_seconds=0.05)
    url, browser = attempts.start_bound()
    state = parse_qs(urlsplit(url).query)['state'][0]
    deadline = time.monotonic() + 1.0
    while state in attempts._attempts and time.monotonic() < deadline:
        time.sleep(0.01)
    assert state not in attempts._attempts
    assert attempts.consume_bound(state, browser) is None


def test_timer_start_failure_leaves_no_dangling_attempt(monkeypatch):
    class BrokenTimer:
        def __init__(self, *_args, **_kwargs):
            self.daemon = False

        def start(self):
            raise RuntimeError('cannot start timer')

        def cancel(self):
            pass

    monkeypatch.setattr('app.sign_in_attempts.threading.Timer', BrokenTimer)
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    with pytest.raises(RuntimeError, match='cannot start timer'):
        attempts.start_bound()
    assert attempts._attempts == {}


def test_consume_cancels_active_timer(monkeypatch):
    cancelled = []

    class SpyTimer:
        def __init__(self, *_args, **_kwargs):
            self.daemon = False

        def start(self):
            pass

        def cancel(self):
            cancelled.append(True)

    monkeypatch.setattr('app.sign_in_attempts.threading.Timer', SpyTimer)
    attempts = SignInAttempts('test-client', 'http://localhost:8765/oauth/callback')
    url, browser = attempts.start_bound()
    state = parse_qs(urlsplit(url).query)['state'][0]
    assert attempts.consume_bound(state, browser) is not None
    assert cancelled == [True]


@pytest.mark.parametrize('lifetime', [0, -1, 601, True, '10'])
def test_invalid_lifetime_is_rejected(lifetime):
    with pytest.raises(ValueError):
        SignInAttempts('test-client', 'http://localhost:8765/oauth/callback', lifetime_seconds=lifetime)
