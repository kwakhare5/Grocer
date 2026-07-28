"""Local webhook authentication boundary; no live actions are connected."""

import asyncio
import hmac
import re
import threading

import psycopg
from fastapi import FastAPI, Header, HTTPException, Request

from app.disconnect_requests import DisconnectRequests
from app.shopping import Shopping


def create_app(secret, pending=None, store=None, *, local_polling=False, hosted_safe=False):
    if not isinstance(secret, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}', secret):
        raise ValueError('Invalid Telegram webhook secret')
    if (pending is None) != (store is None):
        raise ValueError('Pending connections and storage must be configured together')
    if pending is not None and pending.allowed_user_id != store.allowed_user_id:
        raise ValueError('Telegram users must match')
    app = FastAPI()
    failure_lock = threading.Lock()
    seen_updates = set()
    seen_lock = threading.Lock()
    disconnects = DisconnectRequests()
    shopping = Shopping(store) if store is not None else None

    @app.post('/telegram/webhook')
    async def webhook(request: Request, x_telegram_bot_api_secret_token: str = Header(default='')):
        if not x_telegram_bot_api_secret_token.isascii() or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret):
            raise HTTPException(status_code=403, detail='Forbidden')
        if pending is None:
            raise HTTPException(status_code=503, detail='Telegram webhook is not enabled')
        try:
            update = await request.json()
        except ValueError:
            raise HTTPException(status_code=400, detail='Invalid update') from None
        if hosted_safe:
            update_id = update.get('update_id') if isinstance(update, dict) else None
            if type(update_id) is not int or update_id < 0:
                raise HTTPException(status_code=400, detail='Invalid update ID')
            with seen_lock:
                if update_id in seen_updates:
                    return {'ok': True}
                if len(seen_updates) >= 10000:
                    raise HTTPException(status_code=503, detail='Update capacity reached')
                seen_updates.add(update_id)
            callback = update.get('callback_query')
            if (pending.is_allowed_message(update) and not pending.is_allowed_start(update)) or (
                isinstance(callback, dict) and isinstance(callback.get('data'), str)
                and callback['data'].startswith(('a_', 'd_'))
            ):
                return {'ok': True}
        if pending.is_allowed_message(update) and update['message']['text'] == '/disconnect':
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
                        'reply_markup': {'inline_keyboard': [[{'text': 'Disconnect', 'callback_data': token}]]}}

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
            reply = {'method': 'sendMessage', 'chat_id': pending.allowed_user_id, 'text': text}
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

        def complete_confirmation():
            callback_data = callback.get('data')
            if isinstance(callback_data, str) and callback_data.startswith('a_'):
                result = shopping.choose(callback_data)
                if len(result) > 200:
                    result = 'Product details are too long to display. Please try another search.'
                return answer(result)
            with failure_lock:
                if isinstance(callback_data, str) and callback_data.startswith('d_'):
                    snapshot = disconnects.consume(callback_data)
                    if snapshot is None:
                        return answer('This confirmation is no longer active. If needed, try again.')
                    try:
                        deleted = store.delete_if_current(pending.allowed_user_id, snapshot)
                    except psycopg.Error:
                        return answer('Could not confirm disconnection. Please try again.')
                    return answer('Swiggy disconnected.' if deleted else 'Connection changed. Please try again.')
                credential = pending.confirm(update)
                if credential is None:
                    return answer('This confirmation is no longer active. If needed, sign in again.')
                try:
                    store.save(pending.allowed_user_id, credential)
                except psycopg.Error:
                    return answer('Could not confirm. Please sign in again.')
            return answer('Swiggy connected.')

        return await asyncio.to_thread(complete_confirmation)

    return app
