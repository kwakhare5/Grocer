"""Thread-safe persistent keep-alive HTTPS pool using Python's standard library."""

import http.client
import io
import math
import ssl
import threading
import time
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.parse import urlsplit

REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_STALE_SOCKET_ERRORS = (
    http.client.RemoteDisconnected,
    BrokenPipeError,
    ConnectionResetError,
    ssl.SSLEOFError,
    http.client.BadStatusLine,
    http.client.ResponseNotReady,
)
_DEFAULT_ERROR_BODY_BYTES = 65536
_READ_CHUNK_BYTES = 65536


class ResponseTooLargeError(ValueError):
    """Raised when an HTTPS response body exceeds the caller's byte limit."""


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: object
    body: bytes

    def read(self, size=-1):
        if size is None or size < 0:
            return self.body
        return self.body[:size]


def _safe_close(obj):
    if obj is None:
        return
    try:
        obj.close()
    except OSError:
        pass


def _validate_https_url(url):
    if not isinstance(url, str) or not url or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise ValueError('Invalid HTTPS URL')
    parsed = urlsplit(url)
    if parsed.scheme.lower() != 'https':
        raise ValueError('Only https:// URLs are allowed')
    if parsed.username is not None or parsed.password is not None:
        raise ValueError('URLs with credentials are not allowed')
    host = parsed.hostname
    if not host:
        raise ValueError('URL must include a hostname')
    port = parsed.port
    if port is None:
        port = 443
    elif not (1 <= port <= 65535):
        raise ValueError('URL port out of range')
    target = parsed.path or '/'
    if parsed.query:
        target = f'{target}?{parsed.query}'
    redacted_url = f'{parsed.scheme}://{parsed.netloc}'
    return host, port, target, redacted_url


def _read_body_with_deadline(response, limit, deadline, conn):
    read_chunk = getattr(response, 'read1', None)
    if not callable(read_chunk):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Response read timed out')
        sock = getattr(conn, 'sock', None)
        if sock is not None:
            try:
                sock.settimeout(remaining)
            except OSError:
                pass
        return response.read(limit + 1)
    chunks = []
    total = 0
    need = limit + 1
    while total < need:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Response read timed out')
        sock = getattr(conn, 'sock', None)
        if sock is not None:
            try:
                sock.settimeout(remaining)
            except OSError:
                pass
        chunk = read_chunk(min(_READ_CHUNK_BYTES, need - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b''.join(chunks)


def _prepare_headers(headers):
    prepared = {}
    connection_value = None
    if headers is not None:
        for key, value in headers.items():
            prepared[key] = value
            if key.lower() == 'connection':
                connection_value = value
    if connection_value is None:
        prepared['Connection'] = 'keep-alive'
        caller_wants_close = False
    else:
        tokens = {part.strip().lower() for part in str(connection_value).split(',') if part.strip()}
        caller_wants_close = 'close' in tokens
    return prepared, caller_wants_close


def _connection_tokens(headers):
    if headers is None:
        return frozenset()
    get_all = getattr(headers, 'get_all', None)
    if callable(get_all):
        raw_values = get_all('Connection') or ()
    else:
        value = None
        for key, val in headers.items():
            if key.lower() == 'connection':
                value = val
                break
        raw_values = (value,) if value is not None else ()
    tokens = set()
    for raw in raw_values:
        if isinstance(raw, str):
            for part in raw.split(','):
                token = part.strip().lower()
                if token:
                    tokens.add(token)
    return frozenset(tokens)


def _response_allows_reuse(response, headers, *, caller_wants_close):
    if caller_wants_close or getattr(response, 'will_close', False):
        return False
    tokens = _connection_tokens(headers)
    if 'close' in tokens:
        return False
    version = getattr(response, 'version', 11)
    return not (version == 10 and 'keep-alive' not in tokens)


class HttpsPool:
    """Small per-host LIFO pool of keep-alive HTTPS connections."""

    def __init__(self, *, max_idle_per_host=4, connection_factory=None):
        if type(max_idle_per_host) is not int or max_idle_per_host < 0:
            raise ValueError('max_idle_per_host must be a non-negative integer')
        self._max_idle_per_host = max_idle_per_host
        self._ssl_context = ssl.create_default_context()
        self._connection_factory = connection_factory
        self._lock = threading.Lock()
        self._idle = {}

    def _new_connection(self, host, port, timeout):
        if self._connection_factory is not None:
            return self._connection_factory(host, port, timeout, self._ssl_context)
        return http.client.HTTPSConnection(host, port, timeout=timeout, context=self._ssl_context)

    def _checkout(self, key, timeout):
        host, port = key
        while True:
            with self._lock:
                bucket = self._idle.get(key)
                conn = bucket.pop() if bucket else None
                if bucket is not None and not bucket:
                    del self._idle[key]
            if conn is None:
                return self._new_connection(host, port, timeout), False
            try:
                conn.timeout = timeout
                sock = getattr(conn, 'sock', None)
                if sock is not None:
                    sock.settimeout(timeout)
            except OSError:
                _safe_close(conn)
                continue
            return conn, True

    def _checkin(self, key, conn):
        if self._max_idle_per_host <= 0:
            _safe_close(conn)
            return
        overflow = False
        with self._lock:
            bucket = self._idle.setdefault(key, [])
            if len(bucket) < self._max_idle_per_host:
                bucket.append(conn)
            else:
                overflow = True
        if overflow:
            _safe_close(conn)

    def close_all(self):
        with self._lock:
            conns = [conn for bucket in self._idle.values() for conn in bucket]
            self._idle.clear()
        for conn in conns:
            _safe_close(conn)

    def request(
        self,
        url,
        *,
        method='POST',
        body=None,
        headers=None,
        timeout=15,
        max_bytes=1048576,
        idempotent=False,
    ):
        host, port, target, redacted_url = _validate_https_url(url)
        if not isinstance(method, str) or not method or not method.isascii() or not method.strip():
            raise ValueError('Invalid HTTP method')
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError('Timeout must be a positive finite number')
        if type(max_bytes) is not int or max_bytes < 0:
            raise ValueError('max_bytes must be a non-negative integer')
        if body is not None and not isinstance(body, (bytes, bytearray)):
            raise TypeError('Request body must be bytes, bytearray, or None')
        req_headers, caller_wants_close = _prepare_headers(headers)
        key = (host, port)

        attempt = 0
        while True:
            deadline = time.monotonic() + timeout
            conn, reused = self._checkout(key, timeout)
            keep = False
            response = None
            try:
                conn.request(method, target, body=body, headers=req_headers)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError('Request timed out')
                sock = getattr(conn, 'sock', None)
                if sock is not None:
                    try:
                        sock.settimeout(remaining)
                    except OSError:
                        pass
                response = conn.getresponse()
                status = response.status
                reason = response.reason
                resp_headers = response.headers

                if status in REDIRECT_STATUSES:
                    raise HTTPError(redacted_url, status, reason, resp_headers, None)

                if not (200 <= status < 300):
                    err_limit = min(max_bytes, _DEFAULT_ERROR_BODY_BYTES)
                    err_data = _read_body_with_deadline(response, err_limit, deadline, conn)
                    if len(err_data) > err_limit:
                        err_data = err_data[:err_limit]
                        keep = False
                    else:
                        keep = status >= 200 and _response_allows_reuse(
                            response,
                            resp_headers,
                            caller_wants_close=caller_wants_close,
                        )
                    raise HTTPError(redacted_url, status, reason, resp_headers, io.BytesIO(err_data))

                data = _read_body_with_deadline(response, max_bytes, deadline, conn)
                if len(data) > max_bytes:
                    raise ResponseTooLargeError('Response too large')
                keep = _response_allows_reuse(
                    response,
                    resp_headers,
                    caller_wants_close=caller_wants_close,
                )
                return HttpResponse(status=status, headers=resp_headers, body=data)
            except (HTTPError, ResponseTooLargeError, TimeoutError):
                raise
            except _STALE_SOCKET_ERRORS:
                if idempotent and reused and attempt == 0:
                    attempt += 1
                    continue
                raise
            finally:
                _safe_close(response)
                if keep:
                    self._checkin(key, conn)
                else:
                    _safe_close(conn)


HTTPS_POOL = HttpsPool()
