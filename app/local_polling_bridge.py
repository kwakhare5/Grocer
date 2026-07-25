"""Send a polled update only to the local pilot's authenticated handler."""

import json
import time
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from app.telegram_polling import NoRedirect, telegram_call


def address_callback_id(update, allowed_user_id):
    callback = update.get('callback_query') if isinstance(update, dict) else None
    if not isinstance(callback, dict):
        return None
    sender, message, data, query_id = callback.get('from'), callback.get('message'), callback.get('data'), callback.get('id')
    chat = message.get('chat') if isinstance(message, dict) else None
    if (not isinstance(sender, dict) or type(sender.get('id')) is not int or sender['id'] != allowed_user_id
            or not isinstance(chat, dict) or type(chat.get('id')) is not int or chat['id'] != allowed_user_id
            or chat.get('type') != 'private' or not isinstance(data, str) or not data.startswith('a_')
            or not isinstance(query_id, str) or not 1 <= len(query_id) <= 256):
        return None
    return query_id


def forward_update(port, secret, update, path='/internal/telegram/webhook'):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('Invalid local port')
    if path not in ('/internal/telegram/webhook', '/telegram/webhook'):
        raise ValueError('Invalid local handler path')
    request = Request(f'http://127.0.0.1:{port}{path}', data=json.dumps(update).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'X-Telegram-Bot-Api-Secret-Token': secret})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=150) as response:
        body = response.read(65537)
    if len(body) > 65536:
        raise ValueError('Local handler response too large')
    result = json.loads(body)
    if not isinstance(result, dict):
        raise TypeError('Invalid local handler response')
    return result


def prepare_update(update, planner, port, secret, path='/internal/telegram/webhook'):
    if not isinstance(update, dict) or type(update.get('update_id')) is not int or update['update_id'] < 0:
        raise ValueError('Invalid Telegram update')
    if update['update_id'] <= planner.last_update_id:
        return None
    result = forward_update(port, secret, update, path)
    if result.get('ok') is True:
        planner.reply_for(update)
        return None
    if result.get('method') not in ('sendMessage', 'answerCallbackQuery'):
        raise ValueError('Unsupported Telegram response')
    if address_callback_id(update, planner.allowed_user_id) and result.get('method') == 'answerCallbackQuery':
        text = result.get('text')
        if not isinstance(text, str) or not text:
            raise ValueError('Invalid search response')
        result = {'method': 'sendMessage', 'chat_id': planner.allowed_user_id, 'text': text}
    if result['method'] == 'sendMessage' and result.get('chat_id') != planner.allowed_user_id:
        raise ValueError('Unexpected Telegram recipient')
    planner.reply_for(update)
    return result


def run_polling(token, planner, port, secret):
    if planner.checkpoint is None:
        raise ValueError('A durable local checkpoint is required')
    webhook = telegram_call(token, 'getWebhookInfo', {})
    if not isinstance(webhook, dict) or webhook.get('url') != '':
        raise ValueError('Polling requires a disabled Telegram webhook')
    started = time.monotonic()
    while True:
        if time.monotonic() - started > 5 * 24 * 60 * 60:
            raise ValueError('Local polling session expired')
        updates = telegram_call(token, 'getUpdates', {'offset': planner.last_update_id + 1,
                                                     'timeout': 30, 'allowed_updates': ['message', 'callback_query']})
        if not isinstance(updates, list):
            raise TypeError('Invalid Telegram response')
        for update in updates:
            query_id = address_callback_id(update, planner.allowed_user_id)
            if query_id and type(update.get('update_id')) is int and update['update_id'] > planner.last_update_id:
                try:
                    telegram_call(token, 'answerCallbackQuery', {'callback_query_id': query_id})
                except HTTPError as exc:
                    if exc.code != 400:
                        raise
            action = prepare_update(update, planner, port, secret)
            if action is not None:
                method = action.pop('method')
                telegram_call(token, method, action)
