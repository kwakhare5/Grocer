"""Minimal read-only client for Swiggy's Instamart MCP endpoint."""

import hashlib
import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError

from app.http_pool import HTTPS_POOL, ResponseTooLargeError
from app.instamart_results import SwiggyToolError, _has_error_status, parse_tool_result

MIN_CALL_INTERVAL_SECONDS = 1.0
_MIN_CONFIG_INTERVAL = 0.2
_MAX_CONFIG_INTERVAL = 5.0
MAX_RETRY_AFTER_SECONDS = 300
_READ_ONLY_TOOLS = frozenset({
    'get_addresses', 'search_products', 'get_cart', 'get_orders', 'get_delivery_status', 'get_payment_options',
})
_CART_WRITE_TOOLS = frozenset({'update_cart', 'clear_cart'})
_CHECKOUT_WRITE_TOOLS = frozenset({'checkout', 'confirm_order'})

_SESSION_LOCK = threading.Lock()
_HANDSHAKE_LOCK = threading.Lock()
_PACE_LOCK = threading.Lock()
_LAST_CALL = 0.0
_SESSION_CACHE = None
_SESSION_GEN = 0


class SwiggyAuthError(SwiggyToolError):
    pass


class SwiggyRateLimitError(SwiggyToolError):
    def __init__(self, message='Swiggy rate limit exceeded', *, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


def call_interval_seconds():
    raw = os.environ.get('SWIGGY_MIN_CALL_INTERVAL_SECONDS')
    if raw is None or not raw.strip():
        return MIN_CALL_INTERVAL_SECONDS
    try:
        value = float(raw.strip())
    except ValueError:
        return MIN_CALL_INTERVAL_SECONDS
    if not math.isfinite(value) or not (_MIN_CONFIG_INTERVAL <= value <= _MAX_CONFIG_INTERVAL):
        return MIN_CALL_INTERVAL_SECONDS
    return value


def _reserve_pace_slot():
    global _LAST_CALL
    interval = call_interval_seconds()
    with _PACE_LOCK:
        now = time.monotonic()
        slot = max(now, _LAST_CALL + interval) if _LAST_CALL else now
        _LAST_CALL = slot
        return slot - now


def _pace_call():
    delay = _reserve_pace_slot()
    if delay > 0:
        time.sleep(delay)
    return delay


def _advance_pace_slot(retry_after):
    global _LAST_CALL
    wait = retry_after if retry_after is not None else call_interval_seconds()
    if wait <= 0:
        return
    with _PACE_LOCK:
        target = time.monotonic() + wait
        _LAST_CALL = max(_LAST_CALL, target)


def clear_session_cache():
    global _SESSION_CACHE, _SESSION_GEN
    with _SESSION_LOCK:
        _SESSION_CACHE = None
        _SESSION_GEN += 1


def parse_retry_after(header_value, *, now=None):
    if not isinstance(header_value, str):
        return None
    raw = header_value.strip()
    if not raw:
        return None
    if raw.isascii() and raw.isdigit():
        seconds = int(raw)
        if seconds <= 0:
            return None
        return min(seconds, MAX_RETRY_AFTER_SECONDS)
    try:
        target = parsedate_to_datetime(raw)
    except (ValueError, TypeError, OverflowError):
        return None
    if target is None:
        return None
    if target.tzinfo is None:
        target = target.replace(tzinfo=timezone.utc)
    current = datetime.now(timezone.utc) if now is None else now
    seconds = math.ceil((target - current).total_seconds())
    if seconds <= 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_SECONDS)


def parse_rpc_response(body, request_id):
    if len(body) > 1048576:
        raise SwiggyToolError('Swiggy response too large')
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError):
        raise SwiggyToolError('Swiggy returned invalid data') from None
    if not isinstance(result, dict) or result.get('jsonrpc') != '2.0' or result.get('id') != request_id:
        raise SwiggyToolError('Swiggy request failed')
    error = result.get('error')
    if isinstance(error, dict) and error.get('code') == -32001:
        raise SwiggyAuthError('Swiggy authorization expired')
    if isinstance(error, dict) and error.get('code') == -32000:
        raise SwiggyRateLimitError('Swiggy rate limit exceeded')
    if 'error' in result or not isinstance(result.get('result'), dict):
        raise SwiggyToolError('Swiggy request failed')
    return result['result']


class InstamartClient:
    def __init__(self, token):
        if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
            raise ValueError('Invalid access token')
        self._token = token
        self._token_hash = hashlib.sha256(token.encode('ascii')).digest()
        self._protocol = None
        self._tools = None

    def _invalidate_session(self):
        global _SESSION_CACHE, _SESSION_GEN
        self._protocol = None
        self._tools = None
        with _SESSION_LOCK:
            if _SESSION_CACHE is not None and _SESSION_CACHE[0] == self._token_hash:
                _SESSION_CACHE = None
                _SESSION_GEN += 1

    def _post_or_raise(self, body, headers, *, idempotent):
        try:
            return HTTPS_POOL.request(
                'https://mcp.swiggy.com/im',
                method='POST',
                body=body,
                headers=headers,
                timeout=15,
                max_bytes=1048576,
                idempotent=idempotent,
            )
        except ResponseTooLargeError:
            raise SwiggyToolError('Swiggy response too large') from None
        except HTTPError as exc:
            if exc.code == 429:
                header = exc.headers.get('Retry-After') if exc.headers is not None else None
                retry_after = parse_retry_after(header)
                _advance_pace_slot(retry_after)
                raise SwiggyRateLimitError(
                    'Swiggy rate limit exceeded',
                    retry_after=retry_after,
                ) from None
            if exc.code in (401, 403):
                self._invalidate_session()
            raise

    def _request(self, method, params, request_id, *, idempotent=False):
        payload = {'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params}
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'Authorization': 'Bearer ' + self._token}
        if self._protocol is not None:
            headers['MCP-Protocol-Version'] = self._protocol
        op = params.get('name') if method == 'tools/call' and isinstance(params, dict) and isinstance(params.get('name'), str) else method
        body_bytes = json.dumps(payload).encode('utf-8')
        t0 = time.perf_counter()
        try:
            response = self._post_or_raise(body_bytes, headers, idempotent=idempotent)
            result = parse_rpc_response(response.body, request_id)
        except SwiggyRateLimitError as exc:
            _advance_pace_slot(exc.retry_after)
            print(f'event=timing stage=swiggy op={op} ok=False err=rate_limit ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            raise
        except SwiggyAuthError:
            self._invalidate_session()
            print(f'event=timing stage=swiggy op={op} ok=False err=auth ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            raise
        except Exception as exc:
            print(f'event=timing stage=swiggy op={op} ok=False err={type(exc).__name__} ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
            raise
        print(f'event=timing stage=swiggy op={op} ok=True ms={(time.perf_counter() - t0) * 1000.0:.1f}', flush=True)
        return result

    def _initialized(self):
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'Authorization': 'Bearer ' + self._token, 'MCP-Protocol-Version': self._protocol}
        body = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}).encode('utf-8')
        response = self._post_or_raise(body, headers, idempotent=False)
        if response.status not in (200, 202, 204):
            raise SwiggyToolError('Swiggy initialization failed')

    def _ensure_session(self, *, before_dispatch=None):
        global _SESSION_CACHE, _SESSION_GEN
        with _SESSION_LOCK:
            if _SESSION_CACHE is not None and _SESSION_CACHE[0] == self._token_hash:
                _, self._protocol, self._tools = _SESSION_CACHE
                return False
        with _HANDSHAKE_LOCK:
            with _SESSION_LOCK:
                if _SESSION_CACHE is not None and _SESSION_CACHE[0] == self._token_hash:
                    _, self._protocol, self._tools = _SESSION_CACHE
                    return False
                if _SESSION_CACHE is not None:
                    _SESSION_CACHE = None
                    _SESSION_GEN += 1
                gen = _SESSION_GEN
            self._protocol = None
            self._tools = None
            _pace_call()
            if before_dispatch is not None:
                before_dispatch()
            response = self._request(
                'initialize',
                {'protocolVersion': '2025-03-26', 'capabilities': {},
                 'clientInfo': {'name': 'grocer', 'version': '1.0'}},
                1,
                idempotent=True,
            )
            version = response.get('protocolVersion')
            if version not in ('2025-03-26', '2024-11-05'):
                raise SwiggyToolError('Unsupported Swiggy protocol')
            self._protocol = version
            _pace_call()
            self._initialized()
            _pace_call()
            listing = self._request('tools/list', {}, 2, idempotent=True)
            tools = listing.get('tools')
            if not isinstance(tools, list):
                raise SwiggyToolError('Invalid Swiggy tool list')
            self._tools = frozenset(
                tool['name'] for tool in tools if isinstance(tool, dict) and isinstance(tool.get('name'), str)
            )
            with _SESSION_LOCK:
                if _SESSION_GEN == gen:
                    _SESSION_CACHE = (self._token_hash, self._protocol, self._tools)
            return True

    def _prepare_call(self, name, *, unavailable_msg, before_dispatch=None, check_after_handshake=False):
        self._ensure_session(before_dispatch=before_dispatch)
        if name not in self._tools:
            raise SwiggyToolError(unavailable_msg)
        _pace_call()
        if before_dispatch is not None:
            before_dispatch()

    def raw_call(self, name, arguments, *, before_dispatch=None):
        if name not in _READ_ONLY_TOOLS or not isinstance(arguments, dict):
            raise ValueError('Only read-only product, address, cart, and order tools are supported')
        self._prepare_call(name, unavailable_msg='Swiggy tool is unavailable', before_dispatch=before_dispatch)
        return self._request('tools/call', {'name': name, 'arguments': arguments}, 3, idempotent=True)

    def call(self, name, arguments, *, before_dispatch=None):
        return parse_tool_result(self.raw_call(name, arguments, before_dispatch=before_dispatch))

    def call_cart_write(self, name, arguments, *, before_dispatch=None, on_dispatch=None):
        if name not in _CART_WRITE_TOOLS or not isinstance(arguments, dict):
            raise ValueError('Only cart write tools are supported')
        self._prepare_call(
            name,
            unavailable_msg='Swiggy cart write tool is unavailable',
            before_dispatch=before_dispatch,
            check_after_handshake=True,
        )
        if on_dispatch is not None:
            on_dispatch()
        result = self._request('tools/call', {'name': name, 'arguments': arguments}, 3, idempotent=False)
        if not isinstance(result, dict) or result.get('isError') is True:
            raise SwiggyToolError('Swiggy cart write failed')
        envelope = result.get('structuredContent')
        if not isinstance(envelope, dict) or not envelope:
            envelope = None
            content = result.get('content')
            if isinstance(content, list) and content and isinstance(content[0], dict):
                text = content[0].get('text')
                if isinstance(text, str):
                    try:
                        parsed = json.loads(text)
                    except ValueError:
                        parsed = None
                    if isinstance(parsed, dict):
                        envelope = parsed
        if isinstance(envelope, dict) and (
            envelope.get('success') is False
            or (envelope.get('success') is not True and _has_error_status(envelope))
        ):
            raise SwiggyToolError('Swiggy cart write failed')
        return result

    def call_payment_status(self, arguments, *, before_dispatch=None):
        """Query Swiggy payment status without finalize=true (read-safe check only)."""
        if not isinstance(arguments, dict):
            raise TypeError('Payment status arguments must be a dictionary')
        paas_id = arguments.get('paasId')
        if not isinstance(paas_id, str) or not paas_id.strip():
            raise ValueError('paasId is required to check payment status')
        if arguments.get('finalize') is True:
            raise ValueError('finalize=true is not permitted during read-only payment status checks')
        safe_args = {key: value for key, value in arguments.items() if key != 'finalize'}
        safe_args['finalize'] = False
        self._prepare_call(
            'check_payment_status',
            unavailable_msg='Swiggy payment status tool is unavailable',
            before_dispatch=before_dispatch,
        )
        return self._request('tools/call', {'name': 'check_payment_status', 'arguments': safe_args}, 3, idempotent=False)

    def call_checkout_write(
        self, name, arguments, *, live_checkout_enabled=False, before_dispatch=None, on_dispatch=None,
    ):
        """Execute a checkout or order confirmation tool only when Lock 3 is explicitly enabled."""
        if live_checkout_enabled is not True:
            raise PermissionError('Live ordering is turned off')
        if name not in _CHECKOUT_WRITE_TOOLS or not isinstance(arguments, dict):
            raise ValueError('Only checkout and confirm_order tools are permitted here')
        if name == 'checkout' and arguments.get('confirmDuplicate') is True:
            raise ValueError('confirmDuplicate=true is not permitted')
        self._prepare_call(
            name,
            unavailable_msg='Swiggy checkout tool is unavailable',
            before_dispatch=before_dispatch,
            check_after_handshake=True,
        )
        if on_dispatch is not None:
            on_dispatch()
        return self._request('tools/call', {'name': name, 'arguments': arguments}, 3, idempotent=False)
