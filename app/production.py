"""Explicit hosted composition. Claims are at-most-once, not a durable queue."""

import asyncio
import os
import re
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import psycopg
from fastapi import FastAPI

from app.checkout_attempts import CheckoutAttempts
from app.checkout_rules import parse_budget_cap_paise
from app.connections import ConfirmedConnections, PendingConnections
from app.conversation import GroqInterpreter
from app.db import SharedConnection
from app.http_pool import HTTPS_POOL
from app.local_signin import create_local_app, exchange_code
from app.telegram_webhook import (
    TelegramInbox,
    telegram_call,
)
from app.telegram_webhook import create_app as create_webhook
from app.website import create_website


def create_production_app(settings=None, *, token_exchange=exchange_code, outbound=None):
    settings = os.environ if settings is None else settings
    secret = settings.get('GROCER_WEBHOOK_SECRET', '')
    if settings.get('GROCER_HOSTED_ENABLED') != '1':
        # Even disabled, webhook authentication requires an explicit valid secret.
        return create_disabled_app(secret)
    required = ('GROCER_DATABASE_URL', 'GROCER_ENCRYPTION_KEY', 'GROCER_TELEGRAM_USER_ID',
                'GROCER_CLIENT_ID', 'GROCER_CALLBACK_URL', 'GROCER_REGISTERED_CALLBACK_URL',
                'GROCER_BOT_USERNAME', 'GROCER_TELEGRAM_TOKEN', 'GROQ_API_KEY')
    if any(not settings.get(name) for name in required):
        raise ValueError('Hosted configuration is incomplete')
    interpreter = GroqInterpreter(settings['GROQ_API_KEY'])
    if (settings.get('GROCER_CALLBACK_VERIFIED') != '1'
            or settings.get('GROCER_LOGGING_VERIFIED') != '1'
            or settings.get('GROCER_SINGLE_PROCESS') != '1'
            or settings.get('WEB_CONCURRENCY', '1') != '1'
            or settings.get('LIVE_CHECKOUT_ENABLED', 'false') != 'false'):
        raise ValueError('Hosted prerequisites are not verified')
    callback = settings['GROCER_CALLBACK_URL']
    parsed = urlsplit(callback)
    if (callback != settings['GROCER_REGISTERED_CALLBACK_URL'] or parsed.scheme != 'https'
            or not parsed.hostname or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.path not in ('/', '/oauth/callback') or parsed.query or parsed.fragment):
        raise ValueError('Invalid registered callback')
    backend_origin = settings.get('GROCER_BACKEND_ORIGIN')
    if backend_origin is not None:
        origin_parsed = urlsplit(backend_origin)
        if (origin_parsed.scheme != 'https' or not origin_parsed.hostname or origin_parsed.username
                or origin_parsed.password or origin_parsed.port not in (None, 443)
                or origin_parsed.path not in ('', '/') or origin_parsed.query or origin_parsed.fragment):
            raise ValueError('Invalid backend origin')
    user_id = settings['GROCER_TELEGRAM_USER_ID']
    if not re.fullmatch(r'[1-9][0-9]*', user_id):
        raise ValueError('Invalid Telegram user')
    if not re.fullmatch(r'[0-9]+:[A-Za-z0-9_-]+', settings['GROCER_TELEGRAM_TOKEN']):
        raise ValueError('Invalid Telegram token')
    dsn = settings['GROCER_DATABASE_URL']
    shared_db = SharedConnection(dsn)
    pending = PendingConnections(int(user_id))
    store = ConfirmedConnections(dsn, settings['GROCER_ENCRYPTION_KEY'].encode('ascii'), int(user_id), shared=shared_db)
    website = create_local_app(settings['GROCER_CLIENT_ID'], callback, pending,
                               settings['GROCER_BOT_USERNAME'], hosted_synthetic=True,
                               token_exchange=token_exchange, allowed_origin=backend_origin)
    if outbound is None:
        token = settings['GROCER_TELEGRAM_TOKEN']

        def outbound(action):
            method = action['method']
            if method not in ('sendMessage', 'answerCallbackQuery'):
                raise ValueError('Unsupported Telegram action')
            telegram_call(token, method, {key: value for key, value in action.items() if key != 'method'})

    budget_cap_paise = parse_budget_cap_paise(settings.get('GROCER_BUDGET_CAP_INR'))
    inbox = TelegramInbox(dsn, shared=shared_db)
    checkout_attempts = CheckoutAttempts(dsn, shared=shared_db)
    webhook = create_webhook(secret, pending, store, inbox=inbox,
                             outbound=outbound, disconnect_enabled=True, interpreter=interpreter,
                             checkout_attempts=checkout_attempts, budget_cap_paise=budget_cap_paise,
                             live_checkout_enabled=False)

    @asynccontextmanager
    async def lifespan(_app):
        try:
            await asyncio.to_thread(inbox.purge_expired)
        except (psycopg.Error, OSError):
            pass
        try:
            await asyncio.to_thread(checkout_attempts.purge_expired_terminal)
        except (psycopg.Error, OSError):
            pass
        try:
            yield
        finally:
            await asyncio.to_thread(shared_db.close)
            HTTPS_POOL.close_all()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', website)
    return app


def create_disabled_app(secret):
    webhook = create_webhook(secret, hosted_safe=True)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', create_website())
    return app
