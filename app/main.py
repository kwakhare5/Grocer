import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
from threading import Lock
from urllib.parse import urlencode, urlparse

import httpx
import psycopg
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from psycopg.conninfo import conninfo_to_dict
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.pending import PendingStore


class Tokens(BaseModel):
    model_config = ConfigDict(strict=True)
    access_token: str = Field(min_length=1, max_length=16384, repr=False)
    refresh_token: str = Field(min_length=1, max_length=16384, repr=False)
    token_type: str = Field(pattern=r"(?i)^bearer$")
    expires_in: int = Field(gt=0, le=2147483647)


def create_app(*, transport: httpx.BaseTransport | None = None, local: bool = False) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    pending: dict[str, tuple[float, str, str]] = {}
    lock = Lock()
    headers = {'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'}

    @app.get('/webhook')
    def verify_webhook(request: Request):
        expected = os.getenv('META_VERIFY_TOKEN', '')
        modes = request.query_params.getlist('hub.mode')
        tokens = request.query_params.getlist('hub.verify_token')
        challenges = request.query_params.getlist('hub.challenge')
        if (not expected or not expected.isascii() or len(tokens) != 1 or not tokens[0].isascii()
                or modes != ['subscribe'] or len(challenges) != 1 or not challenges[0]
                or len(challenges[0]) > 256 or not hmac.compare_digest(tokens[0], expected)):
            return PlainTextResponse('Verification failed.', status_code=403, headers=headers)
        return PlainTextResponse(challenges[0], headers=headers)

    @app.post('/webhook')
    async def whatsapp_webhook(request: Request):
        secret = os.getenv('META_APP_SECRET', '')
        signature = request.headers.get('X-Hub-Signature-256', '')
        if not secret or not signature.isascii():
            return PlainTextResponse('Invalid signature.', status_code=401)
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 1024 * 1024:
                return PlainTextResponse('Request too large.', status_code=413)
        expected = 'sha256=' + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return PlainTextResponse('Invalid signature.', status_code=401)
        try:
            payload = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            return PlainTextResponse('Invalid payload.', status_code=400)
        if not isinstance(payload, dict) or payload.get('object') != 'whatsapp_business_account':
            return PlainTextResponse('Invalid payload.', status_code=400)
        entries = payload.get('entry')
        if not isinstance(entries, list):
            return PlainTextResponse('Invalid payload.', status_code=400)
        events = []
        phone_id = os.getenv('META_PHONE_NUMBER_ID', '')
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get('changes'), list):
                return PlainTextResponse('Invalid payload.', status_code=400)
            for change in entry['changes']:
                if not isinstance(change, dict) or change.get('field') != 'messages':
                    return PlainTextResponse('Webhook processing is not available.', status_code=503)
                value = change.get('value')
                if not isinstance(value, dict) or not isinstance(value.get('metadata'), dict):
                    return PlainTextResponse('Invalid payload.', status_code=400)
                if not phone_id or value['metadata'].get('phone_number_id') != phone_id:
                    return PlainTextResponse('Invalid recipient.', status_code=400)
                messages = value.get('messages')
                if messages is None and isinstance(value.get('statuses'), list) and value['statuses']:
                    if not all(isinstance(status, dict) for status in value['statuses']):
                        return PlainTextResponse('Invalid payload.', status_code=400)
                    if any(status.get('status') == 'failed' for status in value['statuses']):
                        logging.getLogger('grocer').warning('WhatsApp delivery reported failure')
                    continue
                if not isinstance(messages, list):
                    return PlainTextResponse('Webhook processing is not available.', status_code=503)
                for message in messages:
                    if not isinstance(message, dict):
                        return PlainTextResponse('Invalid payload.', status_code=400)
                    sender = message.get('from')
                    message_id = message.get('id')
                    if (not isinstance(sender, str) or not sender or len(sender) > 128
                            or not isinstance(message_id, str) or not message_id or len(message_id) > 256):
                        return PlainTextResponse('Invalid payload.', status_code=400)
                    if message.get('type') == 'text':
                        text = message.get('text')
                        content = text.get('body') if isinstance(text, dict) else None
                        if not isinstance(content, str) or not content.startswith('Grocer connect '):
                            return PlainTextResponse('Webhook processing is not available.', status_code=503)
                        reference = content.removeprefix('Grocer connect ')
                        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', reference):
                            return PlainTextResponse('Invalid payload.', status_code=400)
                        events.append(('start', sender, reference, message_id))
                        continue
                    if message.get('type') != 'interactive':
                        return PlainTextResponse('Webhook processing is not available.', status_code=503)
                    interactive = message.get('interactive')
                    if not isinstance(interactive, dict) or interactive.get('type') != 'button_reply':
                        return PlainTextResponse('Webhook processing is not available.', status_code=503)
                    reply = interactive.get('button_reply')
                    button = reply.get('id') if isinstance(reply, dict) else None
                    if not isinstance(button, str) or not button or len(button) > 256:
                        return PlainTextResponse('Invalid payload.', status_code=400)
                    events.append(('confirm', sender, button, message_id))
        if events:
            try:
                key = os.getenv('SWIGGY_PENDING_ENCRYPTION_KEY', '').encode('ascii')
                database = os.getenv('DATABASE_URL', '')
                if not database:
                    raise ValueError('Missing configuration')
                store = PendingStore(database, key)
                for kind, sender, value, message_id in events:
                    if kind == 'confirm':
                        await asyncio.to_thread(store.confirm, sender, value)
                        continue
                    version = os.getenv('META_GRAPH_VERSION', '')
                    token = os.getenv('META_ACCESS_TOKEN', '')
                    if (os.getenv('META_SEND_ENABLED') != 'true' or not token or not phone_id.isdigit()
                            or not re.fullmatch(r'v[0-9]+\.[0-9]+', version)):
                        return PlainTextResponse('Confirmation is unavailable.', status_code=503)
                    button = secrets.token_urlsafe(32)
                    created = await asyncio.to_thread(
                        store.begin_confirmation, value, sender, button, time.time() + 300, message_id=message_id
                    )
                    if not created:
                        continue
                    try:
                        async with httpx.AsyncClient(transport=transport, timeout=8, trust_env=False) as client:
                            response = await client.post(
                                f'https://graph.facebook.com/{version}/{phone_id}/messages',
                                headers={'Authorization': f'Bearer {token}'},
                                json={'messaging_product': 'whatsapp', 'to': sender, 'type': 'interactive',
                                      'interactive': {'type': 'button',
                                          'body': {'text': 'Connect your Swiggy account to this WhatsApp number?'},
                                          'action': {'buttons': [{'type': 'reply', 'reply': {
                                              'id': button, 'title': 'Connect'}}]}}},
                            )
                            response.raise_for_status()
                    except httpx.HTTPError:
                        logging.getLogger('grocer').warning('Confirmation delivery failed or is uncertain')
            except (psycopg.Error, ValueError, UnicodeError):
                return PlainTextResponse('Webhook processing is unavailable.', status_code=503)
        return PlainTextResponse('OK')

    @app.get('/connect/start')
    def start_sign_in():
        client_id = os.getenv('SWIGGY_CLIENT_ID', '')
        redirect_uri = os.getenv('SWIGGY_REDIRECT_URI', '')
        parsed = urlparse(redirect_uri)
        try:
            database = conninfo_to_dict(os.getenv('DATABASE_URL', ''))
            Fernet(os.getenv('SWIGGY_PENDING_ENCRYPTION_KEY', '').encode('ascii'))
            ready = (
                os.getenv('SWIGGY_OAUTH_ENABLED') == 'true'
                and os.getenv('SWIGGY_CALLBACK_VERIFIED') == 'true'
                and os.getenv('SWIGGY_CALLBACK_LOGGING_VERIFIED') == 'true'
                and os.getenv('SWIGGY_PENDING_CLEANUP_VERIFIED') == 'true'
                and database.get('sslmode') == 'verify-full'
                and bool(database.get('host')) and bool(database.get('dbname'))
            )
        except (psycopg.Error, ValueError, UnicodeError):
            ready = False
        allowed_redirect = (
            parsed.scheme == 'http' and parsed.netloc.startswith('localhost:')
            and parsed.netloc.removeprefix('localhost:').isdigit()
            if local else parsed.scheme == 'https' and bool(parsed.netloc)
        )
        if (not ready or not client_id or not allowed_redirect
                or parsed.path != '/oauth/callback' or parsed.query or parsed.fragment):
            raise HTTPException(status_code=503, detail='Swiggy sign-in is not available yet.')
        now = time.monotonic()
        state = secrets.token_urlsafe(32)
        browser = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)
        with lock:
            for key, (expires, _, _) in list(pending.items()):
                if expires <= now:
                    del pending[key]
            if len(pending) >= 100:
                raise HTTPException(status_code=503, detail='Sign-in is busy. Try again.')
            pending[state] = (now + 300, browser, verifier)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        query = urlencode({'response_type': 'code', 'client_id': client_id, 'redirect_uri': redirect_uri,
                           'code_challenge': challenge, 'code_challenge_method': 'S256',
                           'state': state, 'scope': 'mcp:tools'})
        response = RedirectResponse('https://mcp.swiggy.com/auth/authorize?' + query, status_code=303,
                                    headers=headers)
        response.set_cookie('grocer_signin', browser, max_age=300, secure=True, httponly=True, samesite='lax')
        return response

    @app.get('/oauth/callback')
    def oauth_callback(request: Request):
        failure = PlainTextResponse('Swiggy sign-in could not be completed.', status_code=400, headers=headers)
        states = request.query_params.getlist('state')
        codes = request.query_params.getlist('code')
        if (len(states) != 1 or not states[0].isascii() or len(codes) != 1
                or not codes[0] or 'error' in request.query_params):
            return failure
        with lock:
            record = pending.get(states[0])
            if record is None:
                return failure
            expiry, browser, verifier = record
            if expiry <= time.monotonic():
                del pending[states[0]]
                return failure
            cookie = request.cookies.get('grocer_signin', '')
            if not cookie.isascii() or not secrets.compare_digest(cookie, browser):
                return failure
            del pending[states[0]]
        database = os.getenv('DATABASE_URL', '')
        client_id = os.getenv('SWIGGY_CLIENT_ID', '')
        redirect = os.getenv('SWIGGY_REDIRECT_URI', '')
        try:
            key = os.getenv('SWIGGY_PENDING_ENCRYPTION_KEY', '').encode('ascii')
            Fernet(key)
            if not database or not client_id or not redirect:
                raise ValueError('Missing configuration')
            with httpx.Client(transport=transport, timeout=8, follow_redirects=False, trust_env=False) as client:
                reply = client.post('https://mcp.swiggy.com/auth/token', json={
                    'grant_type': 'authorization_code', 'client_id': client_id, 'code': codes[0],
                    'code_verifier': verifier, 'redirect_uri': redirect,
                })
                reply.raise_for_status()
                payload = reply.json()
                if not isinstance(payload, dict) or payload.get('success') is False:
                    raise ValueError('Invalid response')
                tokens = Tokens.model_validate(payload)
            session = secrets.token_urlsafe(32)
            reference = secrets.token_urlsafe(32)
            credentials = tokens.model_dump()
            credentials['expires_at'] = int(time.time()) + tokens.expires_in
            PendingStore(database, key).save(session, reference, credentials, time.time() + 300)
        except (httpx.HTTPError, psycopg.Error, ValueError, ValidationError, UnicodeError):
            return PlainTextResponse('Swiggy sign-in is unavailable.', status_code=503, headers=headers)
        response = RedirectResponse('/connect/pending', status_code=303, headers=headers)
        response.set_cookie('grocer_pending', session, max_age=300, secure=True, httponly=True, samesite='lax')
        response.delete_cookie('grocer_signin', secure=True, httponly=True, samesite='lax')
        return response

    @app.get('/connect/pending')
    def pending_page(request: Request):
        try:
            key = os.getenv('SWIGGY_PENDING_ENCRYPTION_KEY', '').encode('ascii')
            database = os.getenv('DATABASE_URL', '')
            if not database:
                raise ValueError('Missing configuration')
            reference = PendingStore(database, key).reference(request.cookies.get('grocer_pending', ''), time.time())
        except (psycopg.Error, ValueError, UnicodeError):
            return PlainTextResponse('Swiggy sign-in is unavailable.', status_code=503, headers=headers)
        if reference is None:
            return PlainTextResponse('No pending sign-in.', status_code=404, headers=headers)
        query = urlencode({'text': f'Grocer connect {reference}'})
        return HTMLResponse(
            '<!doctype html><html lang="en"><title>Continue to WhatsApp</title>'
            '<p>Sign-in received. Your account is not linked to WhatsApp yet.</p>'
            f'<a href="https://wa.me/?{query}" rel="noreferrer">Open WhatsApp</a></html>',
            headers=headers,
        )

    return app


app = create_app()
