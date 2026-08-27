"""Composition of disabled hosted-facing boundaries; no provider calls."""

from fastapi import FastAPI
from psycopg.conninfo import conninfo_to_dict

from app.confirmed_connections import ConfirmedConnections
from app.local_signin import create_local_app, exchange_code
from app.pending_connection import PendingConnections
from app.telegram_inbox import TelegramInbox
from app.telegram_webhook import create_app as create_webhook
from app.website import create_website


def create_app(webhook_secret, *, database_url=None, encryption_key=None, allowed_user_id=None,
               synthetic_signin=False, client_id=None, redirect_uri=None, bot_username=None,
               token_exchange=None, real_signin=False, callback_verified=False,
               hosted_logging_verified=False, synthetic_telegram=False, telegram_outbound=None):
    configured = (database_url, encryption_key, allowed_user_id)
    if any(value is not None for value in configured):
        if any(value is None for value in configured):
            raise ValueError('Hosted storage configuration must be complete')
        pending = PendingConnections(allowed_user_id)
        store = ConfirmedConnections(database_url, encryption_key, allowed_user_id)
    else:
        pending = store = None
    signin_config = (client_id, redirect_uri, bot_username, token_exchange)
    if real_signin is True:
        raise ValueError('Real hosted sign-in is not enabled')
    elif real_signin is not False or callback_verified is not False or hosted_logging_verified is not False:
        raise ValueError('Real sign-in must be explicitly enabled')
    elif synthetic_signin is True:
        if (pending is None or not all(signin_config) or not callable(token_exchange)
                or token_exchange is exchange_code or not redirect_uri.startswith('https://')):
            raise ValueError('Synthetic sign-in configuration must be complete')
        website = create_local_app(client_id, redirect_uri, pending, bot_username,
                                   hosted_synthetic=True, token_exchange=token_exchange)
    elif synthetic_signin is not False or any(value is not None for value in signin_config):
        raise ValueError('Synthetic sign-in must be explicitly enabled')
    else:
        website = create_website()
    if synthetic_telegram is True:
        if pending is None or not callable(telegram_outbound):
            raise ValueError('Synthetic Telegram configuration must be complete')
        info = conninfo_to_dict(database_url)
        if (info.get('host') != '127.0.0.1' or info.get('hostaddr', '127.0.0.1') != '127.0.0.1'
                or info.get('dbname') != 'grocer_test' or 'service' in info):
            raise ValueError('Synthetic Telegram requires disposable local database')
        inbox = TelegramInbox(database_url)
    elif synthetic_telegram is not False or telegram_outbound is not None:
        raise ValueError('Synthetic Telegram must be explicitly enabled')
    else:
        inbox = None
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    webhook = create_webhook(webhook_secret, pending, store, hosted_safe=inbox is None,
                             inbox=inbox, outbound=telegram_outbound)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', website)
    return app

