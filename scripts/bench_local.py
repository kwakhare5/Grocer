"""Repeatable local benchmark: DB connects, Groq/Swiggy calls, and p50/p95 ms."""

import io
import json
import os
import statistics
import sys
import time
from pathlib import Path
from secrets import randbits

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import psycopg
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GROQ_URL, GroqInterpreter
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_inbox import TelegramInbox
from app.telegram_webhook import create_app

SCENARIOS = (
    ('hi', 'hi', {'intent': 'chat_help', 'query': None, 'quantity': None, 'prompt': None, 'items': None}),
    ('cart', 'show my cart', {'intent': 'cart_lookup', 'query': None, 'quantity': None, 'prompt': None, 'items': None}),
    ('milk', 'milk', {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None}),
    ('orders', 'show my orders', {'intent': 'order_history', 'query': None, 'quantity': None, 'prompt': None, 'items': None}),
    ('addresses', 'show my addresses', {'intent': 'address_list', 'query': None, 'quantity': None, 'prompt': None, 'items': None}),
)
RUNS_PER_SCENARIO = 5


def _json_resp(payload):
    resp = io.BytesIO(json.dumps(payload).encode('utf-8'))
    resp.status = 200
    return resp


def _rpc_resp(result, request_id):
    return _json_resp({'jsonrpc': '2.0', 'id': request_id, 'result': result})


def _percentile(samples, pct):
    ordered = sorted(samples)
    idx = min(len(ordered) - 1, max(0, round((pct / 100.0) * (len(ordered) - 1))))
    return ordered[idx]


def main():
    dsn = os.environ.get('GROCER_TEST_DATABASE_URL')
    if not dsn:
        raise SystemExit('GROCER_TEST_DATABASE_URL is required (disposable local PostgreSQL only)')

    user_id = 42
    store = ConfirmedConnections(dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok-bench', 'ref-bench', expires_at=2000000000))
    pending = PendingConnections(user_id)
    inbox = TelegramInbox(dsn)
    app = create_app(
        'bench-secret',
        pending,
        store,
        inbox=inbox,
        outbound=lambda _action: None,
        interpreter=GroqInterpreter('gsk_synthetic'),
    )
    client = TestClient(app)

    counts = {'db': 0, 'groq': 0, 'swiggy': 0}
    current_intent = [SCENARIOS[0][2]]

    real_connect = psycopg.connect

    def counting_connect(*args, **kwargs):
        counts['db'] += 1
        return real_connect(*args, **kwargs)

    import urllib.request

    def fake_open(_self, request, timeout=15):
        if request.full_url == GROQ_URL:
            counts['groq'] += 1
            return _json_resp({'choices': [{'message': {'content': json.dumps(current_intent[0])}}]})
        if request.full_url == 'https://mcp.swiggy.com/im':
            payload = json.loads(request.data.decode('utf-8'))
            method = payload['method']
            if method == 'notifications/initialized':
                resp = io.BytesIO(b'')
                resp.status = 202
                return resp
            if method == 'initialize':
                return _rpc_resp({'protocolVersion': '2025-03-26'}, payload['id'])
            if method == 'tools/list':
                tools = ('get_addresses', 'search_products', 'get_cart', 'get_orders', 'get_delivery_status')
                return _rpc_resp({'tools': [{'name': name} for name in tools]}, payload['id'])
            counts['swiggy'] += 1
            name = payload['params']['name']
            if name == 'get_addresses':
                return _rpc_resp({'structuredContent': {
                    'addresses': [{'id': 'addr-1', 'addressLine': '12 Green Lane', 'addressCategory': 'HOME', 'addressTag': 'Home'}],
                    'pagination': {'total': 1, 'hasMore': False},
                    'resolution': {'defaultAddressId': 'addr-1'},
                }}, payload['id'])
            if name == 'search_products':
                return _rpc_resp({'structuredContent': {
                    'products': [{
                        'displayName': 'Amul Taaza',
                        'inStock': True,
                        'isAvail': True,
                        'variations': [{
                            'spinId': 'spin-1', 'skuId': 'sku-1', 'quantityDescription': '1 L',
                            'price': {'offerPrice': 68}, 'isInStockAndAvailable': True,
                        }],
                    }],
                    'similarProducts': [],
                }}, payload['id'])
            if name == 'get_cart':
                return _rpc_resp({'structuredContent': {
                    'items': [{'itemName': 'Amul Taaza', 'itemVariant': '1 L', 'quantity': 1, 'discountedFinalPrice': 68}],
                    'billBreakdown': {'lineItems': [{'label': 'Item Total', 'value': '₹68'}], 'toPay': {'label': 'To Pay', 'value': '₹68'}},
                }}, payload['id'])
            if name == 'get_orders':
                return _rpc_resp({'structuredContent': {'orders': [], 'hasMore': False}}, payload['id'])
        raise AssertionError(f'Unexpected request: {request.full_url}')

    psycopg.connect = counting_connect
    urllib.request.OpenerDirector.open = fake_open
    client_module._LAST_CALL = 0.0
    client_module.clear_session_cache()

    # Warm MCP session once so steady-state numbers are clear.
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'bench-secret'}
    client.post('/telegram/webhook', headers=headers, json={
        'update_id': randbits(62),
        'message': {'from': {'id': user_id}, 'chat': {'id': user_id, 'type': 'private'}, 'text': 'milk'},
    })

    print(f'{"scenario":<12} {"p50_ms":>8} {"p95_ms":>8} {"db/req":>8} {"groq/req":>9} {"swiggy/req":>11}')
    for label, text, intent in SCENARIOS:
        current_intent[0] = intent
        samples = []
        totals = {'db': 0, 'groq': 0, 'swiggy': 0}
        for _ in range(RUNS_PER_SCENARIO):
            counts['db'] = counts['groq'] = counts['swiggy'] = 0
            start = time.perf_counter()
            resp = client.post('/telegram/webhook', headers=headers, json={
                'update_id': randbits(62),
                'message': {'from': {'id': user_id}, 'chat': {'id': user_id, 'type': 'private'}, 'text': text},
            })
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            assert resp.status_code == 200
            samples.append(elapsed_ms)
            for key in totals:
                totals[key] += counts[key]
        print(
            f'{label:<12} '
            f'{statistics.median(samples):>8.1f} '
            f'{_percentile(samples, 95):>8.1f} '
            f'{totals["db"] / RUNS_PER_SCENARIO:>8.1f} '
            f'{totals["groq"] / RUNS_PER_SCENARIO:>9.1f} '
            f'{totals["swiggy"] / RUNS_PER_SCENARIO:>11.1f}'
        )


if __name__ == '__main__':
    main()
