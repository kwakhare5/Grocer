import concurrent.futures
import http.client
import ssl
import threading
import time
from urllib.error import HTTPError

import pytest

from app.http_pool import (
    HTTPS_POOL,
    HttpResponse,
    HttpsPool,
    ResponseTooLargeError,
)


class FakeSocket:
    def __init__(self, timeout):
        self.timeout = timeout
        self.timeouts = [timeout]
        self.fail_settimeout = False

    def settimeout(self, timeout):
        if self.fail_settimeout:
            raise OSError('socket closed')
        self.timeout = timeout
        self.timeouts.append(timeout)


class FakeResponse:
    def __init__(self, status=200, reason='OK', headers=None, body=b'ok', *, version=11, will_close=False):
        self.status = status
        self.reason = reason
        self.headers = _make_headers(headers)
        self._body = body
        self.version = version
        self.will_close = will_close
        self.closed = False

    def read(self, amt=None):
        if amt is None or amt < 0:
            return self._body
        return self._body[:amt]

    def close(self):
        self.closed = True


def _make_headers(headers):
    msg = http.client.HTTPMessage()
    if headers:
        if isinstance(headers, dict):
            for key, value in headers.items():
                msg[key] = value
        else:
            for key, value in headers:
                msg[key] = value
    return msg


class FakeConnection:
    def __init__(self, host, port, timeout, context, handler):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.context = context
        self.sock = FakeSocket(timeout)
        self._handler = handler
        self.requests = []
        self.closed = False
        self.pending_response = None

    def request(self, method, target, body=None, headers=None):
        self.requests.append((method, target, body, dict(headers or {})))
        outcome = self._handler(self, method, target, body, headers)
        if isinstance(outcome, BaseException):
            raise outcome
        self.pending_response = outcome

    def getresponse(self):
        response = self.pending_response
        self.pending_response = None
        if isinstance(response, BaseException):
            raise response
        return response

    def close(self):
        self.closed = True


def _make_pool(handler, *, max_idle_per_host=4):
    created = []

    def factory(host, port, timeout, context):
        conn = FakeConnection(host, port, timeout, context, handler)
        created.append(conn)
        return conn

    return HttpsPool(max_idle_per_host=max_idle_per_host, connection_factory=factory), created


def test_reuses_connection_and_sets_keep_alive_without_mutating_headers():
    pool, created = _make_pool(lambda *_: FakeResponse(body=b'hello'))
    caller_headers = {'X-Test': '1'}

    first = pool.request('https://api.example.com/v1/items?a=1#frag', method='GET', headers=caller_headers)
    second = pool.request('https://api.example.com/v1/cart', method='POST', body=b'{}', headers=caller_headers)

    assert isinstance(first, HttpResponse)
    assert first.status == 200
    assert first.body == b'hello'
    assert first.read() == b'hello'
    assert second.body == b'hello'
    assert caller_headers == {'X-Test': '1'}
    assert len(created) == 1
    assert created[0].closed is False
    assert created[0].requests[0] == ('GET', '/v1/items?a=1', None, {'X-Test': '1', 'Connection': 'keep-alive'})
    assert created[0].requests[1] == ('POST', '/v1/cart', b'{}', {'X-Test': '1', 'Connection': 'keep-alive'})


def test_separates_pools_by_host_and_port():
    pool, created = _make_pool(lambda *_: FakeResponse())

    pool.request('https://a.example.com/one', method='GET')
    pool.request('https://b.example.com/one', method='GET')
    pool.request('https://a.example.com:8443/one', method='GET')

    assert [(c.host, c.port) for c in created] == [
        ('a.example.com', 443),
        ('b.example.com', 443),
        ('a.example.com', 8443),
    ]


def test_updates_timeout_on_reused_socket_and_replaces_dead_socket():
    pool, created = _make_pool(lambda *_: FakeResponse())

    pool.request('https://api.example.com/a', timeout=15)
    pool.request('https://api.example.com/b', timeout=3)

    assert len(created) == 1
    assert created[0].timeout == 3
    assert created[0].sock.timeouts[0] == 15
    assert 3 in created[0].sock.timeouts
    assert created[0].sock.timeouts[-1] <= 3

    created[0].sock.fail_settimeout = True
    pool.request('https://api.example.com/c', timeout=7)

    assert len(created) == 2
    assert created[0].closed is True
    assert created[1].timeout == 7


def test_concurrent_requests_do_not_hold_pool_lock_during_io():
    barrier = threading.Barrier(3, timeout=3)

    def handler(*_):
        barrier.wait()
        return FakeResponse(body=b'parallel')

    pool, created = _make_pool(handler, max_idle_per_host=2)
    def worker():
        return pool.request('https://api.example.com/read', method='GET', idempotent=True).body

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(worker) for _ in range(3)]
        results = [future.result(timeout=5) for future in futures]

    assert results == [b'parallel'] * 3
    assert len(created) == 3
    assert sum(1 for c in created if c.closed) == 1
    assert sum(1 for c in created if not c.closed) == 2

    pool.close_all()
    assert all(c.closed for c in created)


@pytest.mark.parametrize(
    'bad_url',
    [
        '',
        'http://api.example.com/test',
        'ftp://api.example.com/test',
        'https://user:pass@api.example.com/test',
        'https://user@api.example.com/test',
        'https:///missing-host',
        'https://api.example.com:0/test',
        'https://api.example.com:70000/test',
        'https://api.example.com/bad\r\npath',
        'https://api.example.com/bad path',
    ],
)
def test_rejects_invalid_or_unsafe_urls(bad_url):
    pool, created = _make_pool(lambda *_: FakeResponse())

    with pytest.raises(ValueError):
        pool.request(bad_url)

    assert created == []


@pytest.mark.parametrize('bad_timeout', [0, -1, True, False, float('nan'), float('inf')])
def test_rejects_invalid_timeouts(bad_timeout):
    pool, created = _make_pool(lambda *_: FakeResponse())

    with pytest.raises(ValueError):
        pool.request('https://api.example.com/a', timeout=bad_timeout)

    assert created == []


@pytest.mark.parametrize('status', [301, 302, 303, 307, 308])
def test_blocks_redirects_and_closes_socket(status):
    pool, created = _make_pool(
        lambda *_: FakeResponse(status=status, reason='Redirect', headers={'Location': 'https://evil.example/'})
    )

    with pytest.raises(HTTPError) as exc_info:
        pool.request('https://api.example.com/start', method='GET', idempotent=True)

    assert exc_info.value.code == status
    assert exc_info.value.headers.get('Location') == 'https://evil.example/'
    assert len(created) == 1
    assert created[0].closed is True


def test_non_2xx_raises_http_error_with_readable_body_and_reuses_clean_socket():
    responses = [
        FakeResponse(status=429, reason='Too Many Requests', headers={'Retry-After': '2'}, body=b'slow down'),
        FakeResponse(status=200, body=b'recovered'),
    ]
    pool, created = _make_pool(lambda *_: responses.pop(0))

    with pytest.raises(HTTPError) as exc_info:
        pool.request('https://api.example.com/op', method='GET', idempotent=True)

    assert exc_info.value.code == 429
    assert exc_info.value.headers.get('Retry-After') == '2'
    assert exc_info.value.read() == b'slow down'
    assert len(created) == 1
    assert created[0].closed is False

    ok = pool.request('https://api.example.com/op', method='GET', idempotent=True)
    assert ok.body == b'recovered'
    assert len(created) == 1


def test_non_2xx_oversize_error_body_is_truncated_and_drops_socket():
    pool, created = _make_pool(lambda *_: FakeResponse(status=500, reason='Error', body=b'x' * 70000))

    with pytest.raises(HTTPError) as exc_info:
        pool.request('https://api.example.com/op', max_bytes=100000)

    assert exc_info.value.code == 500
    assert len(exc_info.value.read()) == 65536
    assert created[0].closed is True


def test_max_bytes_enforced_and_drops_socket_on_overflow():
    responses = [
        FakeResponse(status=200, body=b'12345'),
        FakeResponse(status=200, body=b'123456'),
    ]
    pool, created = _make_pool(lambda *_: responses.pop(0))

    ok = pool.request('https://api.example.com/ok', method='GET', max_bytes=5)
    assert ok.body == b'12345'
    assert created[0].closed is False

    with pytest.raises(ResponseTooLargeError):
        pool.request('https://api.example.com/big', method='GET', max_bytes=5)

    assert created[0].closed is True


def test_closes_socket_on_connection_close_header_caller_close_and_http10():
    responses = [
        FakeResponse(headers=[('Connection', 'keep-alive'), ('Connection', 'close')]),
        FakeResponse(),
        FakeResponse(version=10),
        FakeResponse(version=10, headers={'Connection': 'Keep-Alive'}),
        FakeResponse(),
    ]
    pool, created = _make_pool(lambda *_: responses.pop(0))

    pool.request('https://api.example.com/1')
    assert created[0].closed is True

    pool.request('https://api.example.com/2', headers={'Connection': 'close'})
    assert created[1].closed is True

    pool.request('https://api.example.com/3')
    assert created[2].closed is True

    pool.request('https://api.example.com/4')
    assert created[3].closed is False

    pool.request('https://api.example.com/5')
    assert len(created) == 4


@pytest.mark.parametrize(
    'stale_exc',
    [
        http.client.RemoteDisconnected('closed'),
        BrokenPipeError('broken'),
        ConnectionResetError('reset'),
        ssl.SSLEOFError(8, 'EOF occurred in violation of protocol'),
        http.client.BadStatusLine(''),
        http.client.ResponseNotReady('not ready'),
    ],
)
def test_idempotent_retries_once_on_reused_stale_socket(stale_exc):
    calls = 0

    def handler(conn, *_):
        nonlocal calls
        calls += 1
        if calls == 2:
            return stale_exc
        return FakeResponse(body=f'call-{calls}'.encode())

    pool, created = _make_pool(handler)
    assert pool.request('https://api.example.com/warm', method='GET', idempotent=True).body == b'call-1'
    assert pool.request('https://api.example.com/read', method='GET', idempotent=True).body == b'call-3'

    assert calls == 3
    assert len(created) == 2
    assert created[0].closed is True
    assert created[1].closed is False


def test_idempotent_stops_after_one_retry_and_does_not_retry_fresh_socket():
    calls = 0

    def always_stale(*_):
        nonlocal calls
        calls += 1
        return http.client.RemoteDisconnected('closed')

    pool, created = _make_pool(always_stale)
    with pytest.raises(http.client.RemoteDisconnected):
        pool.request('https://api.example.com/read', method='GET', idempotent=True)
    assert calls == 1
    assert len(created) == 1

    warm_then_stale_calls = 0

    def handler(*_):
        nonlocal warm_then_stale_calls
        warm_then_stale_calls += 1
        if warm_then_stale_calls == 1:
            return FakeResponse(body=b'warm')
        return ConnectionResetError('reset')

    pool2, created2 = _make_pool(handler)
    pool2.request('https://api.example.com/warm', method='GET', idempotent=True)
    with pytest.raises(ConnectionResetError):
        pool2.request('https://api.example.com/read', method='GET', idempotent=True)
    assert warm_then_stale_calls == 3
    assert len(created2) == 2
    assert all(c.closed for c in created2)


@pytest.mark.parametrize(
    'write_exc',
    [
        http.client.RemoteDisconnected('closed'),
        BrokenPipeError('broken'),
        ConnectionResetError('reset'),
        TimeoutError('timed out'),
    ],
)
def test_non_idempotent_write_never_retries(write_exc):
    calls = 0

    def handler(*_):
        nonlocal calls
        calls += 1
        if calls == 1:
            return FakeResponse(body=b'warm')
        return write_exc

    pool, created = _make_pool(handler)
    pool.request('https://api.example.com/warm', method='GET', idempotent=True)

    with pytest.raises(type(write_exc)):
        pool.request('https://api.example.com/write', method='POST', body=b'{}', idempotent=False)

    assert calls == 2
    assert len(created) == 1
    assert created[0].closed is True


def test_idempotent_never_retries_timeout():
    calls = 0

    def handler(*_):
        nonlocal calls
        calls += 1
        if calls == 1:
            return FakeResponse(body=b'warm')
        return TimeoutError('timed out')

    pool, created = _make_pool(handler)
    pool.request('https://api.example.com/warm', method='GET', idempotent=True)

    with pytest.raises(TimeoutError):
        pool.request('https://api.example.com/read', method='GET', idempotent=True)

    assert calls == 2
    assert len(created) == 1
    assert created[0].closed is True


def test_ignores_system_proxy_env_vars_and_default_pool_singleton(monkeypatch):
    monkeypatch.setenv('HTTPS_PROXY', 'http://proxy.invalid:8080')
    monkeypatch.setenv('https_proxy', 'http://proxy.invalid:8080')
    monkeypatch.setenv('ALL_PROXY', 'http://proxy.invalid:8080')

    seen = []

    class RecordingHTTPSConnection:
        def __init__(self, host, port, timeout=None, context=None):
            seen.append((host, port, timeout, context is not None))
            self.timeout = timeout
            self.sock = FakeSocket(timeout)

        def request(self, method, target, body=None, headers=None):
            pass

        def getresponse(self):
            return FakeResponse(body=b'direct')

        def close(self):
            pass

    monkeypatch.setattr(http.client, 'HTTPSConnection', RecordingHTTPSConnection)
    pool = HttpsPool()
    resp = pool.request('https://api.example.com/direct', method='GET', timeout=4)

    assert resp.body == b'direct'
    assert seen == [('api.example.com', 443, 4, True)]
    assert isinstance(HTTPS_POOL, HttpsPool)


def test_slow_connection_factory_does_not_block_pool_checkout():
    started = threading.Event()
    release = threading.Event()

    def slow_factory(host, port, timeout, context):
        started.set()
        release.wait(timeout=2)
        return FakeConnection(host, port, timeout, context, lambda *_: FakeResponse())

    slow_pool = HttpsPool(connection_factory=slow_factory)
    t = threading.Thread(target=lambda: slow_pool.request('https://slow.example/a'))
    t.start()
    assert started.wait(timeout=2)

    t0 = time.monotonic()
    slow_pool.close_all()
    assert time.monotonic() - t0 < 1.0

    release.set()
    t.join(timeout=3)


def test_http_error_redacts_url_path_and_bot_token():
    pool, _created = _make_pool(lambda *_: FakeResponse(status=400, reason='Bad Request', body=b'bad'))
    secret_url = 'https://api.telegram.org/bot12345:SUPERSECRETTOKEN/sendMessage?chat_id=99'

    with pytest.raises(HTTPError) as exc_info:
        pool.request(secret_url, method='POST', body=b'{}')

    assert exc_info.value.url == 'https://api.telegram.org'
    assert 'SUPERSECRETTOKEN' not in str(exc_info.value)
    assert 'sendMessage' not in exc_info.value.url


def test_redirect_error_redacts_url_path():
    pool, _created = _make_pool(
        lambda *_: FakeResponse(status=302, reason='Found', headers={'Location': 'https://evil.example/'})
    )
    secret_url = 'https://api.telegram.org/bot12345:SECRET/getMe'

    with pytest.raises(HTTPError) as exc_info:
        pool.request(secret_url, method='GET', idempotent=True)

    assert exc_info.value.url == 'https://api.telegram.org'
    assert 'SECRET' not in str(exc_info.value)


def test_slow_trickle_response_hits_wall_clock_deadline():
    class TrickleResponse(FakeResponse):
        def read1(self, amt=None):
            time.sleep(0.06)
            return b'x'

    pool, created = _make_pool(lambda *_: TrickleResponse(status=200))

    with pytest.raises(TimeoutError):
        pool.request('https://api.example.com/slow', method='GET', timeout=0.1)

    assert created[0].closed is True


def test_getresponse_applies_remaining_deadline_to_socket():
    def handler(*_):
        time.sleep(0.05)
        return FakeResponse(body=b'ok')

    pool, created = _make_pool(handler)
    resp = pool.request('https://api.example.com/ok', method='GET', timeout=1.0)
    assert resp.body == b'ok'
    assert any(0 < val < 1.0 for val in created[0].sock.timeouts)
