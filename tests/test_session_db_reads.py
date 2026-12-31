"""Tests for reduced redundant DB reads while preserving write-path and credential safety."""

import io
import json

import pytest
from cryptography.fernet import Fernet

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.pending_connection import PendingConnection
from app.shopping import ChoiceExpired, ReconnectRequired, Shopping


class CountingStore:
    """Forwards to a real ConfirmedConnections store while counting DB read calls."""

    def __init__(self, inner):
        self._inner = inner
        self.snapshot_calls = 0
        self.load_snapshot_calls = 0

    @property
    def allowed_user_id(self):
        return self._inner.allowed_user_id

    def reset_counts(self):
        self.snapshot_calls = 0
        self.load_snapshot_calls = 0

    def snapshot(self, user_id):
        self.snapshot_calls += 1
        return self._inner.snapshot(user_id)

    def load_snapshot(self, user_id, snapshot):
        self.load_snapshot_calls += 1
        return self._inner.load_snapshot(user_id, snapshot)

    def replace_if_current(self, user_id, snapshot, credential):
        return self._inner.replace_if_current(user_id, snapshot, credential)


def _swiggy_result(result, req_id):
    return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': req_id, 'result': result}).encode('utf-8'))


def _make_fake_swiggy(seen_auth=None, seen_tools=None):
    def fake_open(_self, request, timeout):
        payload = json.loads(request.data.decode('utf-8'))
        method = payload['method']
        if seen_auth is not None and method == 'tools/call':
            seen_auth.append(request.get_header('Authorization'))
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            return _swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
        if method == 'tools/list':
            return _swiggy_result(
                {'tools': [{'name': n} for n in ('get_addresses', 'search_products', 'get_cart', 'update_cart')]},
                payload['id'],
            )
        name = payload['params']['name']
        if seen_tools is not None:
            seen_tools.append(name)
        if name == 'get_addresses':
            return _swiggy_result({'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'addr-1', 'addressLine': '12 Green Lane', 'isDefault': True}],
                'pagination': {'total': 1, 'hasMore': False},
                'resolution': {'defaultAddressId': 'addr-1'},
            }}}, payload['id'])
        if name == 'search_products':
            return _swiggy_result({'structuredContent': {'success': True, 'data': {
                'products': [{
                    'displayName': 'Amul Taaza', 'inStock': True, 'isAvail': True,
                    'variations': [{'spinId': 's1', 'skuId': 'k1', 'quantityDescription': '1 L',
                                    'price': {'offerPrice': 68}, 'isInStockAndAvailable': True}],
                }],
                'similarProducts': [],
            }}}, payload['id'])
        if name == 'get_cart':
            return _swiggy_result({'structuredContent': {'success': True, 'data': {'items': []}}}, payload['id'])
        if name == 'update_cart':
            return _swiggy_result({'structuredContent': {'success': True, 'data': {'items': []}}}, payload['id'])
        raise AssertionError(f'Unexpected tool: {name}')

    return fake_open


def test_search_cold_and_warm_cache_reduce_db_reads(local_test_dsn, monkeypatch):
    user_id = 96001
    real_store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    real_store.save(user_id, PendingConnection('tok-cold', 'ref-cold', expires_at=2000000000))
    store = CountingStore(real_store)
    shopping = Shopping(store)

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, _make_fake_swiggy())
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    text, _kb = shopping.search('milk')
    assert text == 'Amul Taaza — 1 L — ₹68'
    assert store.snapshot_calls == 5
    assert store.load_snapshot_calls == 2

    store.reset_counts()
    text, _kb = shopping.search('milk')
    assert text == 'Amul Taaza — 1 L — ₹68'
    assert store.snapshot_calls == 3
    assert store.load_snapshot_calls == 1

    # Disconnected search fails on the first snapshot check without a second lookup.
    snap = real_store.snapshot(user_id)
    assert real_store.delete_if_current(user_id, snap)
    store.reset_counts()
    text, kb = shopping.search('milk')
    assert text == 'Please sign in to Swiggy again.'
    assert kb is None
    assert store.snapshot_calls == 1
    assert store.load_snapshot_calls == 0


def test_single_read_call_drops_mid_read_snapshot_checks(local_test_dsn, monkeypatch):
    user_id = 96002
    real_store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    real_store.save(user_id, PendingConnection('tok-cart', 'ref-cart', expires_at=2000000000))
    store = CountingStore(real_store)
    shopping = Shopping(store)

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, _make_fake_swiggy())
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    assert 'empty' in shopping.cart().lower()
    assert store.snapshot_calls == 3
    assert store.load_snapshot_calls == 1


def test_write_call_still_checks_snapshot_before_dispatch_and_aborts(local_test_dsn, monkeypatch):
    user_id = 96003
    real_store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    real_store.save(user_id, PendingConnection('tok-old', 'ref-old', expires_at=2000000000))
    old_snap = real_store.snapshot(user_id)
    store = CountingStore(real_store)
    shopping = Shopping(store)

    seen_tools = []
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, _make_fake_swiggy(seen_tools=seen_tools))
    # Force _ensure_session to hit time.sleep so we can swap the DB connection before dispatch.
    monkeypatch.setattr(client_module, '_LAST_CALL', client_module.time.monotonic())

    def reconnect_during_wait(_delay):
        real_store.save(user_id, PendingConnection('tok-new', 'ref-new', expires_at=2000000000))

    monkeypatch.setattr(client_module.time, 'sleep', reconnect_during_wait)

    dispatched = False

    def on_dispatch():
        nonlocal dispatched
        dispatched = True

    with pytest.raises(ChoiceExpired):
        shopping._write_call(
            'update_cart',
            {'items': [{'spinId': 's1', 'quantity': 1}]},
            expected_snapshot=old_snap,
            on_dispatch=on_dispatch,
        )

    assert dispatched is False
    assert 'update_cart' not in seen_tools
    assert store.snapshot_calls >= 2

    # Disconnected connection also aborts cleanly before dispatch.
    current_snap = real_store.snapshot(user_id)
    assert real_store.delete_if_current(user_id, current_snap)
    store.reset_counts()
    with pytest.raises(ReconnectRequired):
        shopping._write_call(
            'update_cart',
            {'items': [{'spinId': 's1', 'quantity': 1}]},
            expected_snapshot=current_snap,
            on_dispatch=on_dispatch,
        )
    assert dispatched is False
    assert 'update_cart' not in seen_tools


def test_credentials_never_cached_across_separate_searches(local_test_dsn, monkeypatch):
    user_id = 96004
    real_store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    real_store.save(user_id, PendingConnection('tok-one', 'ref-one', expires_at=2000000000))
    store = CountingStore(real_store)
    shopping = Shopping(store)

    seen_auth = []
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, _make_fake_swiggy(seen_auth=seen_auth))
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    shopping.search('milk')
    assert seen_auth == ['Bearer tok-one', 'Bearer tok-one']

    real_store.save(user_id, PendingConnection('tok-two', 'ref-two', expires_at=2000000000))
    seen_auth.clear()
    shopping.search('milk')
    assert seen_auth == ['Bearer tok-two', 'Bearer tok-two']
