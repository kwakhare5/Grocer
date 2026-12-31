"""Telegram API access and local update checkpointing."""

import json
import os
import time
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler

from app.http_pool import HTTPS_POOL, ResponseTooLargeError

_TELEGRAM_TIMEOUTS = {
    'answerCallbackQuery': 3,
    'sendMessage': 15,
    'getUpdates': 40,
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ReplyPlanner:
    def __init__(self, allowed_user_id, checkpoint=None):
        if type(allowed_user_id) is not int or allowed_user_id <= 0:
            raise ValueError('A positive Telegram user ID is required')
        self.allowed_user_id = allowed_user_id
        self.last_update_id = -1
        self.checkpoint = checkpoint
        if checkpoint is not None and checkpoint.exists():
            contents = checkpoint.read_text(encoding='ascii')
            if contents and not contents.endswith('\n'):
                raise ValueError('Invalid update checkpoint')
            for line in contents.splitlines():
                if not line.isascii() or not line.isdecimal():
                    raise ValueError('Invalid update checkpoint')
                update_id = int(line)
                if update_id <= self.last_update_id:
                    raise ValueError('Invalid update checkpoint')
                self.last_update_id = update_id

    def reply_for(self, update):
        update_id = update.get('update_id')
        if type(update_id) is not int or update_id <= self.last_update_id:
            return None
        if self.checkpoint is not None:
            with self.checkpoint.open('a', encoding='ascii') as checkpoint:
                checkpoint.write(f'{update_id}\n')
                checkpoint.flush()
                os.fsync(checkpoint.fileno())
        self.last_update_id = update_id
        message = update.get('message')
        if not isinstance(message, dict):
            return None
        sender = message.get('from')
        chat = message.get('chat')
        if not isinstance(sender, dict) or not isinstance(chat, dict):
            return None
        if (type(sender.get('id')) is not int or type(chat.get('id')) is not int
                or sender.get('id') != self.allowed_user_id or chat.get('id') != self.allowed_user_id
                or chat.get('type') != 'private' or not isinstance(message.get('text'), str)):
            return None
        return (self.allowed_user_id, 'Message received.')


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
