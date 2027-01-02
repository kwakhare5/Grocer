"""Telegram webhook authentication, transport helpers, HTML formatting, and update routing."""

import asyncio
import contextlib
import hmac
import html
import http.client
import inspect
import json
import re
import secrets
import threading
import time
from urllib.error import HTTPError

import psycopg
from fastapi import FastAPI, Header, HTTPException, Request

from app.db import AsyncPurger, SharedConnection
from app.http_pool import HTTPS_POOL, ResponseTooLargeError
from app.shopping import Shopping

DEFAULT_RETENTION_HOURS = 24
PURGE_INTERVAL_SECONDS = 3600
_MAX_WEBHOOK_BODY_BYTES = 262_144

_TELEGRAM_TIMEOUTS = {
    'answerCallbackQuery': 3,
    'sendMessage': 15,
    'getUpdates': 40,
}


class DisconnectRequests:
    """One-use, short-lived confirmations bound to an encrypted connection snapshot."""

    def __init__(self, lifetime_seconds=600):
        self._lock = threading.Lock()
        self._lifetime = lifetime_seconds
        self._entries = {}

    def _prune_expired(self, now):
        expired = [token for token, value in self._entries.items() if value[0] <= now]
        for token in expired:
            self._entries.pop(token, None)

    def begin(self, snapshot, update_id, *, local_replay=False):
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        with self._lock:
            now = time.monotonic()
            self._prune_expired(now)
            if local_replay and type(update_id) is int and update_id >= 0:
                for token, value in self._entries.items():
                    if value[2] == update_id and value[1] == snapshot:
                        return token
            self._entries.clear()
            token = 'd_' + secrets.token_urlsafe(24)
            self._entries[token] = (now + self._lifetime, snapshot, update_id)
            return token

    def consume(self, token):
        if not isinstance(token, str):
            return None
        with self._lock:
            now = time.monotonic()
            self._prune_expired(now)
            entry = self._entries.pop(token, None)
            if entry is None:
                return None
            return entry[1]


class TelegramInbox:
    """Durable update claims; callers must commit a send marker before sending."""

    def __init__(self, dsn, *, shared=None):
        if shared is None and (not isinstance(dsn, str) or not dsn):
            raise ValueError('Database connection is required')
        self._db = shared if shared is not None else SharedConnection(dsn)
        self._purger = AsyncPurger(
            lambda: self.purge_expired(isolated=True),
            interval_seconds=PURGE_INTERVAL_SECONDS,
        )

    @staticmethod
    def _validate(update_id):
        if type(update_id) is not int or not 0 <= update_id <= 9223372036854775807:
            raise ValueError('Invalid update ID')

    def purge_expired(self, older_than_hours=DEFAULT_RETENTION_HOURS, *, isolated=False):
        if type(older_than_hours) is not int or older_than_hours <= 0:
            raise ValueError('Retention window must be a positive whole number of hours')
        runner = self._db.run_isolated if isolated else self._db.run
        deleted = runner(lambda conn: conn.execute(
            'DELETE FROM grocer_telegram_inbox WHERE created_at < now() - make_interval(hours => %s)',
            (older_than_hours,),
        ).rowcount)
        self._purger.mark_ran()
        return deleted

    def maybe_purge_async(self):
        return self._purger.trigger()

    def claim_for_send(self, update_id):
        self._validate(update_id)
        row = self._db.run(
            lambda conn: conn.execute(
                "INSERT INTO grocer_telegram_inbox (update_id, state) VALUES (%s, 'sending') "
                'ON CONFLICT DO NOTHING RETURNING update_id',
                (update_id,),
            ).fetchone(),
            retry_read=True,
        )
        return row is not None

    def mark_sent(self, update_id):
        self._validate(update_id)
        row = self._db.run(lambda conn: conn.execute(
            "UPDATE grocer_telegram_inbox SET state = 'sent' "
            "WHERE update_id = %s AND state = 'sending' RETURNING update_id",
            (update_id,),
        ).fetchone())
        return row is not None


def telegram_call(token, method, payload, *, timeout=None):
    """Telegram Bot API client using the shared keep-alive HTTPS pool."""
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

_HEADER_ICONS = (
    ('Your Swiggy cart:', '🛒'),
    ('Recent orders', '📦'),
    ('Delivery status:', '🚚'),
    ('Reorder preview', '🔁'),
    ('Checkout review:', '🧾'),
    ('Choose delivery address:', '📍'),
    ('Choose a delivery address:', '📍'),
)
_BOLD_TOTAL_PREFIXES = (
    'To Pay:',
    'Final total:',
)
_DIVIDER_BEFORE = ('Item Total:', 'Bill breakdown:', 'Bill not available', 'Delivery address:')


def format_telegram_html(text):
    escaped = html.escape(text, quote=False)
    lines = escaped.split('\n')
    out = []
    for idx, line in enumerate(lines):
        if line == '' and idx + 1 < len(lines) and lines[idx + 1].startswith(_DIVIDER_BEFORE):
            out.append('─────────────')
            continue
        icon = next((ic for prefix, ic in _HEADER_ICONS if line.startswith(prefix)), None)
        if icon is not None:
            out.append(f'{icon} <b>{line}</b>')
        elif line.startswith(_BOLD_TOTAL_PREFIXES):
            out.append(f'<b>{line}</b>')
        elif line.startswith('- '):
            out.append(f'• {line[2:]}')
        else:
            out.append(line)
    result = '\n'.join(out)
    if len(result) <= 4096:
        return result
    suffix = '\n…(truncated)'
    budget = 4096 - len(suffix)
    kept = []
    used = 0
    for line in out:
        extra = len(line) + (1 if kept else 0)
        if used + extra > budget:
            break
        kept.append(line)
        used += extra
    if not kept:
        return html.escape(text[:budget].rstrip(), quote=False) + suffix
    return '\n'.join(kept) + suffix


def create_app(secret, pending=None, store=None, *, local_polling=False, hosted_safe=False,
               inbox=None, outbound=None, disconnect_enabled=True, interpreter=None,
               checkout_attempts=None, budget_cap_paise=None, live_checkout_enabled=False):
    if not isinstance(secret, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', secret):
        raise ValueError('Invalid Telegram webhook secret')
    if (pending is None) != (store is None):
        raise ValueError('Pending connections and storage must be configured together')
    if pending is not None and pending.allowed_user_id != store.allowed_user_id:
        raise ValueError('Telegram users must match')
    if (inbox is None) != (outbound is None) or (inbox is not None and (pending is None or hosted_safe or local_polling or not callable(outbound))):
        raise ValueError('Local transport configuration is invalid')
    app = FastAPI()
    failure_lock = threading.Lock()
    disconnects = DisconnectRequests()
    from app.checkout_rules import DEFAULT_BUDGET_CAP_PAISE

    effective_cap = DEFAULT_BUDGET_CAP_PAISE if budget_cap_paise is None else budget_cap_paise
    shopping = (
        Shopping(
            store,
            interpreter=interpreter,
            checkout_attempts=checkout_attempts,
            budget_cap_paise=effective_cap,
            live_checkout_enabled=live_checkout_enabled,
        )
        if store is not None
        else None
    )

    async def send(action):
        result = await asyncio.to_thread(outbound, action)
        if inspect.isawaitable(result):
            await result

    @app.post('/telegram/webhook')
    async def webhook(request: Request, x_telegram_bot_api_secret_token: str = Header(default='')):
        if not x_telegram_bot_api_secret_token.isascii() or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret):
            raise HTTPException(status_code=403, detail='Forbidden')
        if pending is None:
            raise HTTPException(status_code=503, detail='Telegram webhook is not enabled')
        content_length = request.headers.get('content-length')
        if content_length is not None:
            try:
                if int(content_length) > _MAX_WEBHOOK_BODY_BYTES:
                    raise HTTPException(status_code=413, detail='Update too large')
            except ValueError:
                raise HTTPException(status_code=400, detail='Invalid update') from None
        chunks = []
        total_bytes = 0
        async for chunk in request.stream():
            total_bytes += len(chunk)
            if total_bytes > _MAX_WEBHOOK_BODY_BYTES:
                raise HTTPException(status_code=413, detail='Update too large')
            chunks.append(chunk)
        try:
            update = json.loads(b''.join(chunks))
        except ValueError:
            raise HTTPException(status_code=400, detail='Invalid update') from None
        if hosted_safe:
            raise HTTPException(status_code=503, detail='Hosted update processing is not enabled')
        if inbox is None:
            return await process_update(update)
        if not isinstance(update, dict):
            raise HTTPException(status_code=400, detail='Invalid update')
        update_id = update.get('update_id')
        if type(update_id) is not int or not 0 <= update_id <= 9223372036854775807:
            raise HTTPException(status_code=400, detail='Invalid update')
        callback = update.get('callback_query')
        sender = callback.get('from') if isinstance(callback, dict) else None
        message = callback.get('message') if isinstance(callback, dict) else None
        chat = message.get('chat') if isinstance(message, dict) else None
        valid_callback = (isinstance(callback, dict) and isinstance(callback.get('id'), str)
                          and 1 <= len(callback['id']) <= 256 and isinstance(sender, dict)
                          and type(sender.get('id')) is int and sender['id'] == pending.allowed_user_id
                          and isinstance(chat, dict) and type(chat.get('id')) is int
                          and chat['id'] == pending.allowed_user_id and chat.get('type') == 'private')
        if not pending.is_allowed_message(update) and not valid_callback:
            return {'ok': True}
        kind = 'callback' if valid_callback else 'message'
        t_start = time.perf_counter()
        ack_state = {}
        try:
            claimed = await asyncio.to_thread(inbox.claim_for_send, update_id)
            if not claimed:
                return {'ok': True}
            t_proc = time.perf_counter()
            reply = await process_update(update, ack_state=ack_state)
            proc_ms = (time.perf_counter() - t_proc) * 1000.0
            db_in_ms = (t_proc - t_start) * 1000.0
            send_ms = 0.0
            if reply.get('method'):
                t_send = time.perf_counter()
                await send(reply)
                send_ms = (time.perf_counter() - t_send) * 1000.0
            ack_task = ack_state.get('task')
            if ack_task is not None:
                await ack_task
            t_mark = time.perf_counter()
            if not await asyncio.to_thread(inbox.mark_sent, update_id):
                raise RuntimeError('Could not mark sent')
            db_out_ms = (time.perf_counter() - t_mark) * 1000.0
            total_ms = (time.perf_counter() - t_start) * 1000.0
            ack_suffix = ''
            if ack_task is not None:
                ack_ms = ack_state.get('ms', 0.0)
                ack_ok = ack_state.get('ok', False)
                ack_err = ack_state.get('err')
                ack_suffix = f' ack_ms={ack_ms:.1f} ack_ok={ack_ok}'
                if not ack_ok and ack_err:
                    ack_suffix += f' ack_err={ack_err}'
            print(
                f'event=timing stage=webhook kind={kind} ok=True '
                f'db_in_ms={db_in_ms:.1f} proc_ms={proc_ms:.1f} '
                f'send_ms={send_ms:.1f} db_out_ms={db_out_ms:.1f} total_ms={total_ms:.1f}{ack_suffix}',
                flush=True,
            )
        except (psycopg.Error, http.client.HTTPException, OSError, RuntimeError, ValueError):
            ack_task = ack_state.get('task')
            if ack_task is not None and not ack_task.done():
                ack_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await ack_task
            print(
                f'event=timing stage=webhook kind={kind} ok=False total_ms={(time.perf_counter() - t_start) * 1000.0:.1f}',
                flush=True,
            )
            raise HTTPException(status_code=503, detail='Update could not be completed') from None
        inbox.maybe_purge_async()
        if checkout_attempts is not None:
            checkout_attempts.maybe_purge_async()
        return {'ok': True}

    async def process_update(update, *, ack_state=None):
        if pending.is_allowed_message(update) and update['message']['text'].strip().lower() == '/disconnect':
            if not disconnect_enabled:
                return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                        'text': 'Disconnect is not available here.'}
            def request_disconnect():
                with failure_lock:
                    try:
                        snapshot = store.snapshot(pending.allowed_user_id)
                        if snapshot is None:
                            return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                                    'text': 'No Swiggy connection is stored.'}
                        token = disconnects.begin(snapshot, update.get('update_id'), local_replay=local_polling)
                    except (psycopg.Error, OSError, RuntimeError, ValueError):
                        return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                                'text': 'Could not check your connection. Please try again.'}
                return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                        'text': 'Disconnect your Swiggy account?',
                        'reply_markup': {'inline_keyboard': [[
                            {'text': 'Disconnect', 'callback_data': token},
                            {'text': 'Cancel', 'callback_data': f'cx_d_{token}'},
                        ]]}}

            return await asyncio.to_thread(request_disconnect)
        button = pending.begin_confirmation(update, local_replay=local_polling)
        if button is not None:
            return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                    'text': 'Connect this Swiggy account to Telegram?',
                    'reply_markup': {'inline_keyboard': [[{'text': 'Connect', 'callback_data': button}]]}}
        if pending.is_allowed_start(update):
            return {'method': 'sendMessage', 'chat_id': pending.allowed_user_id,
                    'text': 'This link is no longer active. Please sign in again.'}
        if pending.is_allowed_message(update):
            text, keyboard = await asyncio.to_thread(shopping.search, update['message']['text'])
            reply = {
                'method': 'sendMessage',
                'chat_id': pending.allowed_user_id,
                'text': format_telegram_html(text),
                'parse_mode': 'HTML',
            }
            if keyboard is not None:
                reply['reply_markup'] = keyboard
            return reply
        callback = update.get('callback_query') if isinstance(update, dict) else None
        if not isinstance(callback, dict):
            return {'ok': True}
        query_id = callback.get('id')
        sender, message = callback.get('from'), callback.get('message')
        chat = message.get('chat') if isinstance(message, dict) else None
        if (not isinstance(query_id, str) or not 1 <= len(query_id) <= 256
                or not isinstance(sender, dict) or type(sender.get('id')) is not int
                or sender['id'] != pending.allowed_user_id or not isinstance(chat, dict)
                or type(chat.get('id')) is not int or chat['id'] != pending.allowed_user_id
                or chat.get('type') != 'private'):
            return {'ok': True}

        def answer(text):
            return {'method': 'answerCallbackQuery', 'callback_query_id': query_id,
                    'text': text, 'show_alert': True}

        raw_data = callback.get('data')
        action_prefixes = ('ca_', 'cr_', 'cc_', 'sa_', 'to_', 'ro_', 'co_', 'cx_', 'nav_', 'sr_', 'ct_')
        ack_action_prefixes = ('ca_', 'cr_', 'cc_', 'sa_', 'to_', 'ro_', 'co_', 'cx_', 'sr_', 'ct_')
        valid_nav_actions = ('nav_cart', 'nav_addresses', 'nav_orders')
        address_callback = (
            inbox is not None
            and isinstance(raw_data, str)
            and not raw_data.startswith('cx_d_')
            and (
                raw_data.startswith('a_')
                or raw_data.startswith(ack_action_prefixes)
                or raw_data in valid_nav_actions
            )
        )
        local_ack = ack_state if ack_state is not None else {}

        async def run_ack():
            t_ack = time.perf_counter()
            try:
                await asyncio.wait_for(
                    send({'method': 'answerCallbackQuery', 'callback_query_id': query_id}),
                    timeout=3.0,
                )
                local_ack['ok'] = True
            except TimeoutError:
                local_ack['ok'] = False
                local_ack['err'] = 'timeout'
            except HTTPError as exc:
                local_ack['ok'] = False
                local_ack['err'] = str(exc.code)
            except (http.client.HTTPException, OSError, RuntimeError, ValueError) as exc:
                local_ack['ok'] = False
                local_ack['err'] = type(exc).__name__
            finally:
                local_ack['ms'] = (time.perf_counter() - t_ack) * 1000.0

        if address_callback and inbox is not None:
            local_ack['task'] = asyncio.create_task(run_ack())

        def complete_confirmation():
            callback_data = callback.get('data')
            if isinstance(callback_data, str) and callback_data.startswith('cx_d_'):
                with failure_lock:
                    snapshot = disconnects.consume(callback_data[5:])
                if snapshot is None:
                    return answer('This confirmation is no longer active. If needed, try again.')
                return {
                    'method': 'sendMessage',
                    'chat_id': pending.allowed_user_id,
                    'text': 'Cancelled. Your Swiggy account is still connected.',
                }
            if isinstance(callback_data, str) and callback_data.startswith('nav_'):
                if callback_data == 'nav_cart':
                    text, keyboard = shopping.cart_view()
                elif callback_data == 'nav_addresses':
                    text, keyboard = shopping.list_addresses()
                elif callback_data == 'nav_orders':
                    text, keyboard = shopping.order_history(), None
                else:
                    return answer('That option is not available.')
                reply = {
                    'method': 'sendMessage',
                    'chat_id': pending.allowed_user_id,
                    'text': format_telegram_html(text),
                    'parse_mode': 'HTML',
                }
                if keyboard is not None:
                    reply['reply_markup'] = keyboard
                return reply
            if isinstance(callback_data, str) and callback_data.startswith(action_prefixes):
                text, keyboard = shopping.choose_cart_action(callback_data)
                reply = {
                    'method': 'sendMessage',
                    'chat_id': pending.allowed_user_id,
                    'text': format_telegram_html(text),
                    'parse_mode': 'HTML',
                }
                if keyboard is not None:
                    reply['reply_markup'] = keyboard
                return reply
            if isinstance(callback_data, str) and callback_data.startswith('a_'):
                result = shopping.choose(callback_data)
                if len(result) > 200:
                    result = 'Product details are too long to display. Please try another search.'
                if address_callback:
                    return {
                        'method': 'sendMessage',
                        'chat_id': pending.allowed_user_id,
                        'text': format_telegram_html(result),
                        'parse_mode': 'HTML',
                    }
                return answer(result)
            with failure_lock:
                if isinstance(callback_data, str) and callback_data.startswith('d_'):
                    if not disconnect_enabled:
                        return answer('Disconnect is not available here.')
                    snapshot = disconnects.consume(callback_data)
                    if snapshot is None:
                        return answer('This confirmation is no longer active. If needed, try again.')
                    try:
                        deleted = store.delete_if_current(pending.allowed_user_id, snapshot)
                    except psycopg.Error:
                        return answer('Could not confirm disconnection. Please try again.')
                    if deleted:
                        shopping.reset_in_memory_state()
                    return answer('Swiggy disconnected.' if deleted else 'Connection changed. Please try again.')
                confirmation = pending.confirm_with_sequence(update)
                if confirmation is None:
                    return answer('This confirmation is no longer active. If needed, sign in again.')
                credential, sequence = confirmation
                try:
                    store.save(pending.allowed_user_id, credential)
                except psycopg.Error:
                    return answer('Could not confirm. Please sign in again.')
                pending.mark_confirmed(sequence)
                shopping.reset_in_memory_state()
            return answer('Swiggy connected.')

        return await asyncio.to_thread(complete_confirmation)

    return app
