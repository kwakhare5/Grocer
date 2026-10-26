"""Temporary secret-protected read-only probe for Part 2 Swiggy reply shapes."""

import hmac
import json
import math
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
_MAX_DEPTH = 8
_MAX_LIST_SAMPLE = 10


def _safe_key(key):
    if isinstance(key, str) and _SAFE_KEY_RE.fullmatch(key):
        return key
    return '<redacted_key>'


def _merge_shapes(shapes):
    if not shapes:
        return None
    if all(isinstance(shape, dict) and shape.get('type') != 'list' for shape in shapes):
        merged = {}
        for shape in shapes:
            for key, value in shape.items():
                if key not in merged or (merged[key] == 'null' and value != 'null'):
                    merged[key] = value
        return merged
    unique = []
    for shape in shapes:
        if shape not in unique:
            unique.append(shape)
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
        return {_safe_key(key): redact_shape(val, max_depth=max_depth - 1) for key, val in value.items()}
    return type(value).__name__


def _unwrap_envelope(raw_result):
    if not isinstance(raw_result, dict):
        return None, None
    structured = raw_result.get('structuredContent')
    if isinstance(structured, dict):
        return structured, False
    content = raw_result.get('content')
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get('text')
        if isinstance(text, str):
            try:
                parsed = json.loads(text)
            except ValueError:
                return None, False
            if isinstance(parsed, dict):
                return parsed, True
    return None, None


def _redact_raw_result(raw_result):
    if not isinstance(raw_result, dict):
        return {'type': type(raw_result).__name__}
    summary = {
        'isError': raw_result.get('isError') is True,
        'hasStructuredContent': isinstance(raw_result.get('structuredContent'), dict),
        'hasContent': isinstance(raw_result.get('content'), list) and bool(raw_result.get('content')),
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


def _valid_coord(value):
    return not isinstance(value, bool) and type(value) in (int, float) and math.isfinite(value)


def _extract_address_info(raw_result):
    env, _ = _unwrap_envelope(raw_result)
    if not isinstance(env, dict):
        return None, None, None, False, 0
    data = env.get('data') if isinstance(env.get('data'), dict) else env
    addresses = data.get('addresses') if isinstance(data, dict) else None
    if not isinstance(addresses, list) or not addresses:
        return None, None, None, False, 0
    first_id = None
    first_lat = None
    first_lng = None
    for entry in addresses:
        if not isinstance(entry, dict):
            continue
        raw_id = entry.get('id') or entry.get('addressId')
        if first_id is None and isinstance(raw_id, str) and raw_id.strip():
            first_id = raw_id.strip()
        lat = entry.get('lat') if 'lat' in entry else entry.get('latitude')
        lng = entry.get('lng') if 'lng' in entry else entry.get('longitude')
        if not _valid_coord(lat) or not _valid_coord(lng):
            coords = entry.get('location') or entry.get('coordinates')
            if isinstance(coords, dict):
                lat = coords.get('lat') if 'lat' in coords else coords.get('latitude')
                lng = coords.get('lng') if 'lng' in coords else coords.get('longitude')
        if first_lat is None and _valid_coord(lat) and _valid_coord(lng):
            first_lat = lat
            first_lng = lng
    return first_id, first_lat, first_lng, (first_lat is not None and first_lng is not None), len(addresses)


def _extract_first_order(raw_result):
    env, _ = _unwrap_envelope(raw_result)
    if not isinstance(env, dict):
        return None, 0
    root = env.get('data') if isinstance(env.get('data'), dict) else env
    candidates = []
    for key in ('orders', 'activeOrders', 'pastOrders', 'items', 'results'):
        val = root.get(key)
        if isinstance(val, list):
            candidates.append(val)
    if not candidates:
        for val in root.values():
            if isinstance(val, list) and (not val or isinstance(val[0], dict)):
                candidates.append(val)
    for items in candidates:
        if not items:
            continue
        for entry in items:
            if not isinstance(entry, dict):
                continue
            for id_key in ('orderId', 'order_id', 'id'):
                raw_id = entry.get(id_key)
                if isinstance(raw_id, str) and raw_id.strip():
                    return raw_id.strip(), len(items)
                if type(raw_id) is int and not isinstance(raw_id, bool):
                    return str(raw_id), len(items)
        return None, len(items)
    return None, 0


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


def _run_step(fn):
    try:
        raw = fn()
        return raw, {'status': 'ok', 'result': _redact_raw_result(raw)}
    except (SwiggyRateLimitError, SwiggyAuthError, HTTPError, SwiggyToolError, URLError, OSError, TimeoutError, ValueError) as exc:
        return None, _error_summary(exc)


def inspect_part2_shapes(store):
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
    raw_addresses, addr_step = _run_step(lambda: client.raw_call('get_addresses', {}))
    addr_id, lat, lng, has_lat_lng, addr_count = _extract_address_info(raw_addresses)

    raw_orders, orders_step = _run_step(lambda: client.raw_probe_read('get_orders', {'count': 3}))
    recent_order_id, recent_order_count = _extract_first_order(raw_orders)

    raw_active, active_step = _run_step(lambda: client.raw_probe_read('get_orders', {'activeOnly': True, 'count': 1}))
    active_order_id, active_order_count = _extract_first_order(raw_active)

    target_order_id = active_order_id or recent_order_id
    target_source = 'active' if active_order_id else ('recent' if recent_order_id else None)

    delivery_step = {'status': 'skipped', 'reason': 'missing_order_or_address_id'}
    if target_order_id and addr_id:
        _, delivery_step = _run_step(
            lambda: client.raw_probe_read('get_delivery_status', {'orderId': target_order_id, 'addressId': addr_id})
        )

    track_step = {'status': 'skipped', 'reason': 'missing_order_or_lat_lng'}
    if target_order_id and has_lat_lng:
        _, track_step = _run_step(
            lambda: client.raw_probe_read('track_order', {'orderId': target_order_id, 'lat': lat, 'lng': lng})
        )

    return {
        'status': 'ok',
        'writes_called': False,
        'report_error_called': False,
        'hasAddressId': addr_id is not None,
        'hasLatLng': has_lat_lng,
        'addressCount': addr_count,
        'recentOrderCount': recent_order_count,
        'activeOrderCount': active_order_count,
        'targetOrderSource': target_source,
        'get_addresses': addr_step,
        'get_orders_recent': orders_step,
        'get_orders_active': active_step,
        'get_delivery_status': delivery_step,
        'track_order': track_step,
    }


def register_part2_probe_route(app, secret, store):
    @app.post('/internal/part2-probe')
    async def part2_probe(x_telegram_bot_api_secret_token: str | None = Header(default=None)):
        if (not isinstance(x_telegram_bot_api_secret_token, str)
                or not x_telegram_bot_api_secret_token.isascii()
                or not hmac.compare_digest(x_telegram_bot_api_secret_token, secret)):
            return JSONResponse({'detail': 'Forbidden'}, status_code=403)
        return JSONResponse(inspect_part2_shapes(store), status_code=200)
