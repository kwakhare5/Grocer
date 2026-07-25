"""Composition of disabled hosted-facing boundaries; no provider calls."""

from fastapi import FastAPI

from app.telegram_webhook import create_app as create_webhook
from app.website import create_website


def create_app(webhook_secret):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    webhook = create_webhook(webhook_secret)
    app.router.routes.extend(route for route in webhook.routes if getattr(route, 'path', None) == '/telegram/webhook')
    app.mount('/', create_website())
    return app

