"""Composition of disabled hosted-facing boundaries; no provider calls."""

from fastapi import FastAPI

from app.confirmed_connections import ConfirmedConnections
from app.pending_connection import PendingConnections
from app.telegram_webhook import create_app as create_webhook
from app.website import create_website


def create_app(webhook_secret, *, database_url=None, encryption_key=None, allowed_user_id=None):
    configured = (database_url, encryption_key, allowed_user_id)
    if any(value is not None for value in configured):
        if any(value is None for value in configured):
            raise ValueError('Hosted storage configuration must be complete')
        pending = PendingConnections(allowed_user_id)
        store = ConfirmedConnections(database_url, encryption_key, allowed_user_id)
    else:
        pending = store = None
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    webhook = create_webhook(webhook_secret, pending, store, hosted_safe=True)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', create_website())
    return app

