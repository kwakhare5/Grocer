"""Temporary secret-protected read-only probe for Swiggy get_cart schema."""

import hmac
import json
import re
import time
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken
from fastapi import Header
from fastapi.responses import JSONResponse

from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    parse_tool_result,
    select_address,
)

_SAFE_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')
_MAX_DEPTH = 8
_MAX_LIST_SAMPLE = 20


def _safe_key(key):
    if isinstance(key, str) and _SAFE_KEY_RE.fullmatch(key):
        return key
    return '<redacted_key>'


def _merge_shapes(shapes):
    if not shapes:
        return None
    if all(isinstance(s, dict) and s.get('type') != 'list' for s in shapes):
        merged = {}
        for shape in shapes:
            for k, v in shape.items():
                if k not in merged or (merged[k] == 'null' and v != 'null'):
                    merged[k] = v
        return merged
    unique = []
    for s in shapes:
        if s not in unique:
            unique.append(s)
    return unique[0] if len(unique) == 1 else {'oneOf': unique[:5]}


def redact_shape(value, *, max_depth=_MAX_DEPTH):
    if value is None:
        return 'null'
    if isinstance(value, bool):
        return 'bool'
    if isinstance(value, int):
        return 'int'
    if isinstance(value, float):
        return 'float'
    if isinstance(value, str):
        return 'str'
    if max_depth <= 0:
        return 'max_depth'
    if isinstance(value, list):
        sampled = [redact_shape(item, max_depth=max_depth - 1) for item in value[:_MAX_LIST_SAMPLE]]
        return {'type': 'list', 'length': len(value), 'item': _merge_shapes(sampled)}
    if isinstance(value, dict):
        return {_safe_key(k): redact_shape(v, max_depth=max_depth - 1) for k, v in value.items()}
    return type(value).__name__


def summarize_tool_schema(tool_entry):
    if not isinstance(tool_entry, dict):
        return None
    input_schema = tool_entry.get('inputSchema')
    if not isinstance(input_schema, dict):
        return {'properties': {}, 'required': []}
    raw_props = input_schema.get('properties')
    props = {}
    if isinstance(raw_props, dict):
        for prop_name, prop_def in raw_props.items():
            safe_name = _safe_key(prop_name)
            if isinstance(prop_def, dict):
                prop_type = prop_def.get('type')
                props[safe_name] = prop_type if isinstance(prop_type, str) and _SAFE_KEY_RE.fullmatch(prop_type) else 'unknown'
            else:
                props[safe_name] = 'unknown'
    raw_required = input_schema.get('required')
    required = [
        _safe_key(item)
        for item in raw_required
        if isinstance(item, str)
    ] if isinstance(raw_required, list) else []
    return {'properties': props, 'required': required}


def _find_address_arg(schema_summary):
    if not isinstance(schema_summary, dict):
        return None
    required = schema_summary.get('required') or []
    for name in required:
        if isinstance(name, str) and 'address' in name.lower():
            return name
    return None


def _redact_raw_result(raw_result):
    if not isinstance(raw_result, dict):
        return {'shape': redact_shape(raw_result)}
    summary = {
        'isError': bool(raw_result.get('isError')),
        'hasStructuredContent': isinstance(raw_result.get('structuredContent'), dict),
        'hasContent': isinstance(raw_result.get('content'), list),
    }
    if isinstance(raw_result.get('structuredContent'), dict):
        summary['structuredContentShape'] = redact_shape(raw_result['structuredContent'])
    content = raw_result.get('content')
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get('text')
        if isinstance(text, str):
            try:
                parsed = json.loads(text)
            except ValueError:
                summary['contentTextJson'] = False
            else:
                summary['contentTextJson'] = True
                summary['contentTextShape'] = redact_shape(parsed)
    return summary


def inspect_get_cart(store):
    user = store.allowed_user_id
    snapshot = store.snapshot(user)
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
        tool_entry = client.get_tool_schema('get_cart')
        if tool_entry is None:
            return {'status': 'ok', 'tool_found': False}
        schema_summary = summarize_tool_schema(tool_entry)
        address_arg = _find_address_arg(schema_summary)
        called_get_addresses = False
        arguments = {}
        if address_arg is not None:
            called_get_addresses = True
            raw_addresses = client.raw_call('get_addresses', {})
            addresses = parse_tool_result(raw_addresses)
            choices = address_choices(addresses)
            if not choices:
                return {
                    'status': 'ok',
                    'tool_found': True,
                    'input_schema': schema_summary,
                    'called_get_addresses': True,
                    'called_get_cart': False,
                    'address_arg_used': address_arg,
                    'reason': 'no_saved_addresses',
                }
            selected = select_address(addresses) or choices[0][0]
            arguments[address_arg] = selected
        raw_cart = client.raw_call('get_cart', arguments)
        return {
            'status': 'ok',
            'tool_found': True,
            'input_schema': schema_summary,
            'called_get_addresses': called_get_addresses,
            'called_get_cart': True,
            'address_arg_used': address_arg,
            'result': _redact_raw_result(raw_cart),
        }
    except SwiggyRateLimitError as exc:
        return {'status': 'error', 'error_type': 'rate_limited', 'retry_after': exc.retry_after}
    except SwiggyAuthError:
        return {'status': 'error', 'error_type': 'auth_required'}
    except HTTPError as exc:
        if exc.code in (401, 403):
            return {'status': 'error', 'error_type': 'auth_required'}
        return {'status': 'error', 'error_type': 'swiggy_error', 'http_status': exc.code}
    except (SwiggyToolError, URLError, OSError, TimeoutError, ValueError):
        return {'status': 'error', 'error_type': 'swiggy_error'}


def register_cart_probe_route(app, secret, store):
    @app.post('/internal/cart-probe')
    async def cart_probe(x_telegram_bot_api_secret_token: str | None = Header(default=None)):
        if (not isinstance(x_telegram_bot_api_secret_token, str)
                or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret)):
            return JSONResponse({'detail': 'Forbidden'}, status_code=403)
        return JSONResponse(inspect_get_cart(store), status_code=200)
