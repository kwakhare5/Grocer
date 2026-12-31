"""Adapter helper to route legacy opener-style test fakes through HTTPS_POOL."""

import email.message
from urllib.request import Request

from app.http_pool import HTTPS_POOL, HttpResponse, ResponseTooLargeError


def _read_fake_response(raw, max_bytes):
    if hasattr(raw, '__enter__') and hasattr(raw, '__exit__'):
        with raw as response:
            status = getattr(response, 'status', 200)
            headers = getattr(response, 'headers', None) or email.message.Message()
            body = response.read(max_bytes + 1)
    else:
        status = getattr(raw, 'status', 200)
        headers = getattr(raw, 'headers', None) or email.message.Message()
        body = raw.read(max_bytes + 1)
    if len(body) > max_bytes:
        raise ResponseTooLargeError('Response too large')
    return HttpResponse(status=status, headers=headers, body=body)


def patch_https_pool(monkeypatch, opener_fn):
    """Replace HTTPS_POOL.request with an adapter invoking opener_fn(_self, request, timeout)."""

    def fake_request(
        url,
        *,
        method='POST',
        body=None,
        headers=None,
        timeout=15,
        max_bytes=1048576,
        idempotent=False,
    ):
        request = Request(url, data=body, headers=dict(headers or {}), method=method)
        raw = opener_fn(None, request, timeout)
        return _read_fake_response(raw, max_bytes)

    monkeypatch.setattr(HTTPS_POOL, 'request', fake_request)
    return fake_request
