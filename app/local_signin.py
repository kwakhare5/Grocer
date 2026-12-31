"""Swiggy OAuth sign-in, token exchange, and Telegram handoff routes."""

import json
import re
import time
from urllib.error import URLError
from urllib.parse import urlsplit

from fastapi import Request
from fastapi.responses import (
    HTMLResponse,
    PlainTextResponse,
    RedirectResponse,
)

from app.http_pool import HTTPS_POOL, ResponseTooLargeError
from app.pending_connection import PendingConnection
from app.sign_in_attempts import SignInAttempts
from app.website import HEADERS, create_website


def exchange_code(client_id, redirect_uri, code, verifier):
    body = json.dumps({'grant_type': 'authorization_code', 'client_id': client_id,
                       'redirect_uri': redirect_uri, 'code': code, 'code_verifier': verifier}).encode('utf-8')
    try:
        response = HTTPS_POOL.request(
            'https://mcp.swiggy.com/auth/token',
            method='POST',
            body=body,
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            timeout=8,
            max_bytes=65536,
            idempotent=False,
        )
    except ResponseTooLargeError:
        raise ValueError('Token response too large') from None
    return parse_token_response(response.body, now=int(time.time()))


def refresh_token(refresh):
    if not isinstance(refresh, str) or not refresh or len(refresh) > 16384:
        raise ValueError('Invalid refresh token')
    body = json.dumps({'grant_type': 'refresh_token', 'refresh_token': refresh}).encode('utf-8')
    try:
        response = HTTPS_POOL.request(
            'https://mcp.swiggy.com/auth/token',
            method='POST',
            body=body,
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            timeout=8,
            max_bytes=65536,
            idempotent=False,
        )
    except ResponseTooLargeError:
        raise ValueError('Token response too large') from None
    return parse_token_response(response.body, now=int(time.time()))


def parse_token_response(raw, now):
    if len(raw) > 65536:
        raise ValueError('Token response too large')
    payload = json.loads(raw)
    if not isinstance(payload, dict) or payload.get('success') is False:
        raise ValueError('Invalid token response')
    access, refresh, kind, lifetime = (payload.get('access_token'), payload.get('refresh_token'),
                                       payload.get('token_type'), payload.get('expires_in'))
    if (not isinstance(access, str) or not 1 <= len(access) <= 16384
            or not isinstance(refresh, str) or not 1 <= len(refresh) <= 16384
            or not isinstance(kind, str) or kind.lower() != 'bearer'
            or type(lifetime) is not int or not 1 <= lifetime <= 2147483647):
        raise ValueError('Invalid token response')
    return PendingConnection(access_token=access, refresh_token=refresh, expires_at=now + lifetime)


def create_handoff(credential, pending, bot_username):
    if (not isinstance(bot_username, str) or not re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot_username)
            or not bot_username.lower().endswith('bot')):
        raise ValueError('Invalid bot username')
    reference = pending.add(credential)
    return pending.handoff_url(bot_username, reference)


def create_local_app(client_id, redirect_uri, pending=None, bot_username=None, *, hosted_synthetic=False, token_exchange=None, allowed_origin=None):
    if hosted_synthetic and token_exchange is None:
        raise ValueError('Hosted synthetic mode requires an explicit token exchange')
    if (pending is None) != (bot_username is None):
        raise ValueError('Pending connections and bot username must be configured together')
    if bot_username is not None and (not isinstance(bot_username, str)
            or not re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot_username) or not bot_username.lower().endswith('bot')):
        raise ValueError('Invalid bot username')
    attempts = SignInAttempts(client_id, redirect_uri, hosted_synthetic=hosted_synthetic)
    app = create_website(connect_enabled=pending is not None)
    expected = urlsplit(allowed_origin or redirect_uri)

    def correct_origin(request):
        if not hosted_synthetic:
            return True
        actual = request.url
        return (actual.scheme == 'https' and actual.hostname == expected.hostname
                and (actual.port or 443) == (expected.port or 443))

    @app.get('/connect/start')
    def start(request: Request):
        if not correct_origin(request):
            return PlainTextResponse('Swiggy sign-in is unavailable right now. Please try again.', status_code=400, headers=HEADERS)
        if pending is None:
            return PlainTextResponse('Swiggy sign-in is unavailable right now. Please try again.', status_code=503, headers=HEADERS)
        url, browser = attempts.start_bound()
        response = RedirectResponse(url, status_code=303, headers=HEADERS)
        response.set_cookie('grocer_signin', browser, httponly=True, samesite='lax', secure=hosted_synthetic, max_age=600, path='/oauth/callback')
        return response

    @app.get('/oauth/callback')
    def callback(request: Request):
        failure = PlainTextResponse('Swiggy sign-in could not be completed.', status_code=400, headers=HEADERS)
        if not correct_origin(request):
            return failure
        states = request.query_params.getlist('state')
        if len(states) != 1:
            return failure
        verifier = attempts.consume_bound(states[0], request.cookies.get('grocer_signin', ''))
        if verifier is None or request.query_params.get('error') is not None:
            return failure
        codes = request.query_params.getlist('code')
        if len(codes) != 1 or not codes[0] or len(codes[0]) > 16384:
            return failure
        if pending is None:
            return PlainTextResponse('Swiggy sign-in is not available yet.', status_code=503, headers=HEADERS)
        try:
            credential = (token_exchange or exchange_code)(client_id, redirect_uri, codes[0], verifier)
            url = create_handoff(credential, pending, bot_username)
        except (URLError, TimeoutError, OSError, ValueError, UnicodeError, RuntimeError):
            return PlainTextResponse('Swiggy sign-in is unavailable right now. Please try again.', status_code=503, headers=HEADERS)
        response = HTMLResponse(f'<!doctype html><html lang="en"><title>Continue to Telegram</title><p>Sign-in received. Your account is not linked yet.</p><a href="{url}" rel="noreferrer">Open Telegram</a></html>', headers=HEADERS)
        response.delete_cookie('grocer_signin', path='/oauth/callback')
        return response

    return app
