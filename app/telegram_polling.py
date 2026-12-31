"""Telegram Bot API client using the shared keep-alive HTTPS pool."""

import json
import time
from urllib.error import HTTPError

from app.http_pool import HTTPS_POOL, ResponseTooLargeError

_TELEGRAM_TIMEOUTS = {
    'answerCallbackQuery': 3,
    'sendMessage': 15,
    'getUpdates': 40,
}


def telegram_call(token, method, payload, *, timeout=None):
    effective_timeout = _TELEGRAM_TIMEOUTS.get(method, 15) if timeout is None else timeout
    safe_method = method if isinstance(method, str) and method.isascii() and method.isalnum() else 'other'
    t_start = time.perf_counter()
    ok = False
    err = None
    try:
        try:
            response = HTTPS_POOL.request(
                f'https://api.telegram.org/bot{token}/{method}',
                method='POST',
                body=json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json'},
                timeout=effective_timeout,
                idempotent=(method == 'getUpdates'),
            )
        except ResponseTooLargeError:
            err = 'ResponseTooLargeError'
            raise ValueError('Telegram response too large') from None
        result = json.loads(response.body)
        if not isinstance(result, dict) or result.get('ok') is not True:
            raise ValueError('Telegram request failed')
        ok = True
        return result.get('result')
    except Exception as exc:
        if err is None:
            err = str(exc.code) if isinstance(exc, HTTPError) else type(exc).__name__
        raise
    finally:
        ms = (time.perf_counter() - t_start) * 1000.0
        suffix = f' err={err}' if not ok and err else ''
        print(
            f'event=timing stage=telegram method={safe_method} ok={ok} ms={ms:.1f}{suffix}',
            flush=True,
        )
