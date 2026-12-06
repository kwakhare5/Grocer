"""Temporary secret-protected read-only probe for Swiggy checkout tool schemas."""

import hmac
import re
import time
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken
from fastapi import Header
from fastapi.responses import JSONResponse

from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import SwiggyToolError

TARGET_TOOLS = (
    'get_payment_options',
    'checkout',
    'check_payment_status',
    'confirm_order',
)
_SAFE_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')
_SAFE_ENUM_RE = re.compile(r'^[A-Za-z_]{1,24}$')
_SAFE_ANNOTATION_KEYS = ('readOnlyHint', 'destructiveHint', 'idempotentHint', 'openWorldHint')
_MAX_DEPTH = 8


def _safe_key(key):
    if isinstance(key, str) and _SAFE_KEY_RE.fullmatch(key):
        return key
    return '<redacted_key>'


def _redact_schema(node, *, depth=0):
    if depth >= _MAX_DEPTH:
        return 'max_depth'
    if not isinstance(node, dict):
        return None
    out = {}
    raw_type = node.get('type')
    if isinstance(raw_type, str) and _SAFE_ENUM_RE.fullmatch(raw_type):
        out['type'] = raw_type
    elif isinstance(raw_type, list):
        out['type'] = [item for item in raw_type if isinstance(item, str) and _SAFE_ENUM_RE.fullmatch(item)]
    if isinstance(node.get('required'), list):
        out['required'] = [_safe_key(item) for item in node['required'] if isinstance(item, str)]
    if isinstance(node.get('additionalProperties'), bool):
        out['additionalProperties'] = node['additionalProperties']
    if isinstance(node.get('enum'), list):
        safe_enums = [item for item in node['enum'] if isinstance(item, str) and _SAFE_ENUM_RE.fullmatch(item)]
        out['enumCount'] = len(node['enum'])
        if safe_enums and len(safe_enums) == len(node['enum']) and len(safe_enums) <= 12:
            out['enum'] = safe_enums
    if isinstance(node.get('properties'), dict):
        out['properties'] = {
            _safe_key(key): _redact_schema(val, depth=depth + 1)
            for key, val in node['properties'].items()
        }
    if isinstance(node.get('items'), dict):
        out['items'] = _redact_schema(node['items'], depth=depth + 1)
    for combo_key in ('anyOf', 'oneOf', 'allOf'):
        if isinstance(node.get(combo_key), list):
            out[combo_key] = [
                _redact_schema(item, depth=depth + 1)
                for item in node[combo_key][:6]
            ]
    return out


def _redact_annotations(raw):
    if not isinstance(raw, dict):
        return {}
    return {key: raw[key] for key in _SAFE_ANNOTATION_KEYS if type(raw.get(key)) is bool}


def _error_summary(exc):
    if isinstance(exc, SwiggyRateLimitError):
        return {'status': 'error', 'error_type': 'rate_limited', 'retry_after': exc.retry_after}
    if isinstance(exc, SwiggyAuthError):
        return {'status': 'error', 'error_type': 'auth_required'}
    if isinstance(exc, HTTPError):
        if exc.code in (401, 403):
            return {'status': 'error', 'error_type': 'auth_required'}
        return {'status': 'error', 'error_type': 'swiggy_error', 'http_status': exc.code}
    return {'status': 'error', 'error_type': 'swiggy_error'}


def inspect_checkout_schemas(store):
    user = store.allowed_user_id
    try:
        snapshot = store.snapshot(user)
    except (psycopg.Error, ValueError):
        return {'status': 'error', 'error_type': 'unavailable'}
    if snapshot is None:
        return {'status': 'error', 'error_type': 'auth_required'}
    try:
        connection = store.load_snapshot(user, snapshot)
    except (psycopg.Error, InvalidToken, ValueError):
        return {'status': 'error', 'error_type': 'unavailable'}
    if connection.expires_at is None or connection.refresh_uncertain or connection.expires_at <= time.time() + 60:
        return {'status': 'error', 'error_type': 'auth_required'}

    client = InstamartClient(connection.access_token)
    try:
        tools = client.list_tools()
    except (SwiggyRateLimitError, SwiggyAuthError, HTTPError, SwiggyToolError, URLError, OSError, TimeoutError, ValueError) as exc:
        return _error_summary(exc)

    by_name = {
        tool['name']: tool
        for tool in tools
        if isinstance(tool, dict) and isinstance(tool.get('name'), str)
    }
    schemas = {}
    for name in TARGET_TOOLS:
        tool = by_name.get(name)
        if tool is None:
            schemas[name] = {'present': False}
            continue
        schemas[name] = {
            'present': True,
            'annotations': _redact_annotations(tool.get('annotations')),
            'inputSchema': _redact_schema(tool.get('inputSchema')),
        }

    return {
        'status': 'ok',
        'tools_called': False,
        'checkout_called': False,
        'confirm_order_called': False,
        'total_tools_advertised': len(by_name),
        'schemas': schemas,
    }


def register_checkout_probe_route(app, secret, store):
    @app.post('/internal/checkout-probe')
    async def checkout_probe(x_telegram_bot_api_secret_token: str | None = Header(default=None)):
        if (not isinstance(x_telegram_bot_api_secret_token, str)
                or not x_telegram_bot_api_secret_token.isascii()
                or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret)):
            return JSONResponse({'detail': 'Forbidden'}, status_code=403)
        return JSONResponse(inspect_checkout_schemas(store), status_code=200)
