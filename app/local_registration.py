"""Opt-in Swiggy client registration for an exact loopback callback."""

import json
from urllib.request import ProxyHandler, Request, build_opener

from app.sign_in_attempts import SignInAttempts
from app.telegram_polling import NoRedirect


def parse_registration(raw, redirect_uri):
    SignInAttempts('validation', redirect_uri)
    if len(raw) > 65536:
        raise ValueError('Registration response too large')
    data = json.loads(raw)
    if not isinstance(data, dict) or data.get('redirect_uris') != [redirect_uri]:
        raise ValueError('Callback was not confirmed')
    client_id = data.get('client_id')
    if not isinstance(client_id, str) or not 1 <= len(client_id) <= 4096 or not client_id.isascii() or not client_id.isprintable():
        raise ValueError('Invalid client registration')
    return client_id


def register_local_client(redirect_uri):
    SignInAttempts('validation', redirect_uri)
    payload = {'client_name': 'Grocer local sign-in', 'redirect_uris': [redirect_uri],
               'grant_types': ['authorization_code', 'refresh_token'], 'response_types': ['code'],
               'token_endpoint_auth_method': 'none'}
    request = Request('https://mcp.swiggy.com/auth/register', data=json.dumps(payload).encode('utf-8'),
                      headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=20) as response:
        raw = response.read(65537)
    return parse_registration(raw, redirect_uri)
