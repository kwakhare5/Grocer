"""Composition of disabled hosted-facing boundaries; no provider calls."""

from fastapi import FastAPI

from app.confirmed_connections import ConfirmedConnections
from app.local_signin import create_local_app, exchange_code
from app.pending_connection import PendingConnections
from app.telegram_webhook import create_app as create_webhook
from app.website import create_website


def create_app(webhook_secret, *, database_url=None, encryption_key=None, allowed_user_id=None,
               synthetic_signin=False, client_id=None, redirect_uri=None, bot_username=None,
               token_exchange=None, real_signin=False, callback_verified=False,
               hosted_logging_verified=False):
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
        if (synthetic_signin is not False or callback_verified is not True
                or hosted_logging_verified is not True or pending is None
                or not all((client_id, redirect_uri, bot_username)) or token_exchange is not None
                or not redirect_uri.startswith('https://')):
            raise ValueError('Real sign-in configuration must be verified and complete')
        website = create_local_app(client_id, redirect_uri, pending, bot_username,
                                   hosted_synthetic=True, token_exchange=exchange_code)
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
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    webhook = create_webhook(webhook_secret, pending, store, hosted_safe=True)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', website)
    return app

