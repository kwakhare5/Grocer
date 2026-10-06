"""Temporary secret-protected read-only probe for all Swiggy MCP tools."""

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

_SAFE_KEY_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')
_MAX_SCHEMA_DEPTH = 6


def _safe_key(key):
    if isinstance(key, str) and _SAFE_KEY_RE.fullmatch(key):
        return key
    return '<redacted_key>'


def _redact_schema_node(node, *, max_depth=_MAX_SCHEMA_DEPTH):
    if not isinstance(node, dict):
        return {'type': 'unknown'}
    if max_depth <= 0:
        return {'type': 'max_depth'}
    summary = {}
    node_type = node.get('type')
    if isinstance(node_type, str) and _SAFE_KEY_RE.fullmatch(node_type):
        summary['type'] = node_type
    elif isinstance(node_type, list):
        safe_types = [item for item in node_type if isinstance(item, str) and _SAFE_KEY_RE.fullmatch(item)]
        if safe_types:
            summary['type'] = safe_types
    raw_props = node.get('properties')
    if isinstance(raw_props, dict):
        summary['properties'] = {
            _safe_key(key): _redact_schema_node(value, max_depth=max_depth - 1)
            for key, value in raw_props.items()
        }
    raw_required = node.get('required')
    if isinstance(raw_required, list):
        summary['required'] = [_safe_key(item) for item in raw_required if isinstance(item, str)]
    if 'items' in node:
        summary['items'] = _redact_schema_node(node.get('items'), max_depth=max_depth - 1)
    if isinstance(node.get('additionalProperties'), bool):
        summary['additionalProperties'] = node['additionalProperties']
    return summary or {'type': 'unknown'}


def _summarize_tool(tool_entry):
    if not isinstance(tool_entry, dict):
        return None
    name = tool_entry.get('name')
    safe_name = name if isinstance(name, str) and _SAFE_KEY_RE.fullmatch(name) else '<redacted_tool>'
    input_schema = tool_entry.get('inputSchema')
    return {
        'name': safe_name,
        'inputSchema': _redact_schema_node(input_schema),
    }


def inspect_capabilities(store):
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
        all_tools = client.list_tools()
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

    summarized = [entry for entry in (_summarize_tool(tool) for tool in all_tools) if entry is not None]
    summarized.sort(key=lambda entry: entry['name'])
    return {
        'status': 'ok',
        'tools_called': False,
        'tool_count': len(summarized),
        'tools': summarized,
    }


def register_phase5_probe_route(app, secret, store):
    @app.post('/internal/phase5-probe')
    async def phase5_probe(x_telegram_bot_api_secret_token: str | None = Header(default=None)):
        if (not isinstance(x_telegram_bot_api_secret_token, str)
                or not x_telegram_bot_api_secret_token.isascii()
                or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret)):
            return JSONResponse({'detail': 'Forbidden'}, status_code=403)
        return JSONResponse(inspect_capabilities(store), status_code=200)
