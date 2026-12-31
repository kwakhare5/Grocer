from concurrent.futures import ThreadPoolExecutor
from secrets import randbits

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.confirmed_connections import ConfirmedConnections
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_inbox import TelegramInbox
from app.telegram_webhook import create_app


def client_for(dsn, outbound, user):
    store = ConfirmedConnections(dsn, Fernet.generate_key(), user)
    store.save(user, PendingConnection('synthetic', None, expires_at=2000000000))
    return TestClient(create_app('secret', PendingConnections(user), store,
                                 inbox=TelegramInbox(dsn), outbound=outbound))


def update_for(user, text='/unknown'):
    return {'update_id': randbits(62), 'message': {'from': {'id': user},
            'chat': {'id': user, 'type': 'private'}, 'text': text}}


def test_local_transport_claims_once_and_rejects_wrong_sender(local_test_dsn):
    user = randbits(52) + 1
    sent = []
    client = client_for(local_test_dsn, sent.append, user)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    update = update_for(user)
    with ThreadPoolExecutor(max_workers=6) as pool:
        statuses = list(pool.map(lambda _: client.post('/telegram/webhook', headers=headers, json=update).status_code, range(6)))
    assert statuses == [200] * 6
    assert len(sent) == 1
    update = update_for(user)
    update['message']['from']['id'] = user + 1
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 200
    assert client.post('/telegram/webhook', json=update).status_code == 403
    assert len(sent) == 1


def test_uncertain_send_is_not_retried_after_restart(local_test_dsn):
    user = randbits(52) + 1
    attempts = []
    def uncertain(reply):
        attempts.append(reply)
        raise OSError('uncertain')
    client = client_for(local_test_dsn, uncertain, user)
    update = update_for(user)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 503
    restarted = client_for(local_test_dsn, uncertain, user)
    assert restarted.post('/telegram/webhook', headers=headers, json=update).status_code == 200
    assert len(attempts) == 1


def test_crash_after_claim_does_not_process_on_restart(local_test_dsn):
    user = randbits(52) + 1
    update = update_for(user)
    assert TelegramInbox(local_test_dsn).claim(update['update_id'])
    sent = []
    client = client_for(local_test_dsn, sent.append, user)
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update).status_code == 200
    assert sent == []


@pytest.mark.parametrize('expired', [False, True])
def test_address_callback_acknowledged_concurrently_and_result_sent(local_test_dsn, monkeypatch, capsys, expired):
    import io
    import json

    import app.instamart_client as provider

    events = []
    def open_synthetic(_self, request, timeout):
        provider._LAST_CALL = 0
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            result = io.BytesIO(b'')
            result.status = 202
            return result
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        else:
            events.append('search')
            result = {'structuredContent': {'success': True, 'data': {'products': [
                {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
                    {'quantityDescription': '500 ml', 'price': {'offerPrice': 28}, 'isInStockAndAvailable': True}]}]}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, open_synthetic)
    monkeypatch.setattr(provider, '_LAST_CALL', 0.0)
    user = randbits(52) + 1
    sent = []
    def send(action):
        events.append(action['method'])
        sent.append(action)
        if expired and action['method'] == 'answerCallbackQuery':
            from urllib.error import HTTPError
            raise HTTPError('https://example.test', 400, 'expired', {}, None)
    client = client_for(local_test_dsn, send, user)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update_for(user, 'milk')).status_code == 200
    key = sent[0]['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'update_id': randbits(62), 'callback_query': {'id': 'synthetic-qid-999', 'from': {'id': user},
                'message': {'chat': {'id': user, 'type': 'private'}}, 'data': key}}
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    tail = events[-3:]
    assert set(tail) == {'answerCallbackQuery', 'search', 'sendMessage'}
    msg = next(a for a in sent[-2:] if a['method'] == 'sendMessage')
    assert 'Milk' in msg['text'] and '500 ml' in msg['text'] and '28' in msg['text']
    out = capsys.readouterr().out
    expected_ok = 'False' if expired else 'True'
    assert 'event=timing stage=webhook kind=callback ok=True ' in out
    assert f'ack_ok={expected_ok}' in out
    assert 'ack_ms=' in out
    if expired:
        assert 'ack_err=400' in out
    assert 'synthetic-qid-999' not in out
    assert str(user) not in out
    assert 'Milk' not in out


def test_slow_ack_does_not_block_send_message(local_test_dsn, monkeypatch, capsys):
    import io
    import json
    import threading
    import time

    import app.instamart_client as provider

    ack_started = threading.Event()
    release_ack = threading.Event()
    send_saw_ack_still_blocked = []

    def open_synthetic(_self, request, timeout):
        provider._LAST_CALL = 0
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            result = io.BytesIO(b'')
            result.status = 202
            return result
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        else:
            assert ack_started.wait(timeout=1.0)
            result = {'structuredContent': {'success': True, 'data': {'products': [
                {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
                    {'quantityDescription': '500 ml', 'price': {'offerPrice': 28}, 'isInStockAndAvailable': True}]}]}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, open_synthetic)
    monkeypatch.setattr(provider, '_LAST_CALL', 0.0)
    user = randbits(52) + 1
    sent = []

    def send(action):
        sent.append(action)
        if action['method'] == 'answerCallbackQuery':
            ack_started.set()
            release_ack.wait(timeout=2.0)
        elif action['method'] == 'sendMessage' and ack_started.is_set():
            send_saw_ack_still_blocked.append(not release_ack.is_set())
            release_ack.set()

    client = client_for(local_test_dsn, send, user)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update_for(user, 'milk')).status_code == 200
    key = sent[0]['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'update_id': randbits(62), 'callback_query': {'id': 'stalled-qid', 'from': {'id': user},
                'message': {'chat': {'id': user, 'type': 'private'}}, 'data': key}}
    t0 = time.perf_counter()
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert send_saw_ack_still_blocked == [True]
    assert elapsed_ms < 2000.0
    msg = next(a for a in sent[-2:] if a['method'] == 'sendMessage')
    assert 'Milk' in msg['text']
    out = capsys.readouterr().out
    assert 'event=timing stage=webhook kind=callback ok=True ' in out
    assert 'ack_ms=' in out and 'ack_ok=True' in out
    assert 'stalled-qid' not in out


def test_ack_timeout_does_not_fail_or_delay_send_message(local_test_dsn, monkeypatch, capsys):
    import io
    import json
    import threading
    import time

    import app.instamart_client as provider

    release_ack = threading.Event()
    send_elapsed = []

    def open_synthetic(_self, request, timeout):
        provider._LAST_CALL = 0
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            result = io.BytesIO(b'')
            result.status = 202
            return result
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        else:
            result = {'structuredContent': {'success': True, 'data': {'products': [
                {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
                    {'quantityDescription': '500 ml', 'price': {'offerPrice': 28}, 'isInStockAndAvailable': True}]}]}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, open_synthetic)
    monkeypatch.setattr(provider, '_LAST_CALL', 0.0)
    user = randbits(52) + 1
    sent = []
    t_callback = [0.0]

    def send(action):
        sent.append(action)
        if action['method'] == 'answerCallbackQuery':
            release_ack.wait(timeout=5.0)
        elif action['method'] == 'sendMessage' and t_callback[0] > 0:
            send_elapsed.append(time.perf_counter() - t_callback[0])

    client = client_for(local_test_dsn, send, user)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update_for(user, 'milk')).status_code == 200
    key = sent[0]['reply_markup']['inline_keyboard'][0][0]['callback_data']
    callback = {'update_id': randbits(62), 'callback_query': {'id': 'timeout-qid', 'from': {'id': user},
                'message': {'chat': {'id': user, 'type': 'private'}}, 'data': key}}
    t_callback[0] = time.perf_counter()
    try:
        assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    finally:
        release_ack.set()
    assert send_elapsed and send_elapsed[0] < 1.5
    msg = next(a for a in sent[-2:] if a['method'] == 'sendMessage')
    assert 'Milk' in msg['text']
    out = capsys.readouterr().out
    assert 'ack_ok=False ack_err=timeout' in out
    assert 'timeout-qid' not in out


def test_async_outbound_is_awaited(local_test_dsn):
    user = randbits(52) + 1
    sent = []
    async def send(action):
        sent.append(action)
    client = client_for(local_test_dsn, send, user)
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update_for(user)).status_code == 200
    assert len(sent) == 1


def test_database_unavailable_before_claim_returns_error(local_test_dsn):
    user = randbits(52) + 1
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    client = TestClient(create_app('secret', PendingConnections(user), store,
                                  inbox=TelegramInbox('host=127.0.0.1 port=1 dbname=grocer_test connect_timeout=1'),
                                  outbound=lambda action: None))
    assert client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update_for(user)).status_code == 503


def test_disconnect_duplicate_sends_one_prompt(local_test_dsn):
    user = randbits(52) + 1
    sent = []
    client = client_for(local_test_dsn, sent.append, user)
    update = update_for(user, '/disconnect')
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 200
    assert client.post('/telegram/webhook', headers=headers, json=update).status_code == 200
    assert len(sent) == 1
    assert sent[0]['text'] == 'Disconnect your Swiggy account?'


def test_synthetic_http_latency_sample(local_test_dsn):
    from time import perf_counter
    user = randbits(52) + 1
    client = client_for(local_test_dsn, lambda action: None, user)
    start = perf_counter()
    response = client.post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update_for(user))
    print(f'Synthetic local HTTP request: {(perf_counter() - start) * 1000:.1f} ms')
    assert response.status_code == 200


def test_complete_synthetic_hosted_journey(local_test_dsn, monkeypatch):
    import io
    import json
    import re
    from urllib.parse import parse_qs, urlsplit

    import app.instamart_client as provider
    from app.conversation import GROQ_URL
    from app.production import create_production_app

    def open_synthetic(_self, request, timeout):
        if request.full_url == GROQ_URL:
            return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(
                {'intent': 'search', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
            )}}]}).encode())
        provider._LAST_CALL = 0
        payload = json.loads(request.data)
        method = payload['method']
        if method == 'notifications/initialized':
            response = io.BytesIO(b'')
            response.status = 202
            return response
        if method == 'initialize':
            result = {'protocolVersion': '2025-03-26'}
        elif method == 'tools/list':
            result = {'tools': [{'name': 'get_addresses'}, {'name': 'search_products'}]}
        elif payload['params']['name'] == 'get_addresses':
            result = {'structuredContent': {'success': True, 'data': {
                'addresses': [{'id': 'a', 'addressLine': 'First'}, {'id': 'b', 'addressLine': 'Second'}],
                'pagination': {'total': 2, 'hasMore': False}, 'resolution': {}}}}
        else:
            result = {'structuredContent': {'success': True, 'data': {'products': [
                {'displayName': 'Milk', 'inStock': True, 'isAvail': True, 'variations': [
                    {'quantityDescription': '500 ml', 'price': {'offerPrice': 28}, 'isInStockAndAvailable': True}]}]}}}
        return io.BytesIO(json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result}).encode())
    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, open_synthetic)
    monkeypatch.setattr(provider, '_LAST_CALL', 0.0)
    user = randbits(52) + 1
    sent = []
    exchange = lambda *args: PendingConnection('synthetic', None, expires_at=2000000000)
    config = {'GROCER_HOSTED_ENABLED': '1', 'GROCER_WEBHOOK_SECRET': 'secret',
              'GROCER_DATABASE_URL': local_test_dsn, 'GROCER_ENCRYPTION_KEY': Fernet.generate_key().decode(),
              'GROCER_TELEGRAM_USER_ID': str(user), 'GROCER_CLIENT_ID': 'synthetic',
              'GROCER_CALLBACK_URL': 'https://example.test/oauth/callback',
              'GROCER_REGISTERED_CALLBACK_URL': 'https://example.test/oauth/callback',
              'GROCER_BOT_USERNAME': 'ExampleBot', 'GROCER_TELEGRAM_TOKEN': '123:synthetic',
              'GROCER_CALLBACK_VERIFIED': '1', 'GROCER_LOGGING_VERIFIED': '1', 'GROCER_SINGLE_PROCESS': '1',
              'GROQ_API_KEY': 'gsk_synthetic'}
    app = create_production_app(config, token_exchange=exchange, outbound=sent.append)
    client = TestClient(app, base_url='https://example.test', follow_redirects=False)
    state = parse_qs(urlsplit(client.get('/connect/start').headers['location']).query)['state'][0]
    page = client.get('/oauth/callback', params={'state': state, 'code': 'synthetic'})
    reference = re.search(r't.me/ExampleBot\?start=([\w-]+)', page.text).group(1)
    headers = {'X-Telegram-Bot-Api-Secret-Token': 'secret'}
    assert client.post('/telegram/webhook', headers=headers, json=update_for(user, '/start ' + reference)).status_code == 200
    key = sent[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
    def callback(key):
        return {'update_id': randbits(62), 'callback_query': {'id': 'synthetic', 'from': {'id': user},
                'message': {'chat': {'id': user, 'type': 'private'}}, 'data': key}}
    assert client.post('/telegram/webhook', headers=headers, json=callback(key)).status_code == 200
    assert sent[-1]['text'] == 'Swiggy connected.'
    assert client.post('/telegram/webhook', headers=headers, json=update_for(user, 'milk')).status_code == 200
    key = sent[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
    assert client.post('/telegram/webhook', headers=headers, json=callback(key)).status_code == 200
    last_two = sent[-2:]
    assert {a['method'] for a in last_two} == {'answerCallbackQuery', 'sendMessage'}
    msg = next(a for a in last_two if a['method'] == 'sendMessage')
    assert 'Milk' in msg['text'] and '28' in msg['text']


def test_webhook_uses_claim_for_send_and_triggers_async_purge_after_send(local_test_dsn, monkeypatch):
    import psycopg

    from app.checkout_attempts import CheckoutAttempts

    user = randbits(52) + 1
    events = []
    inbox = TelegramInbox(local_test_dsn)
    checkout_attempts = CheckoutAttempts(local_test_dsn)

    real_claim_for_send = inbox.claim_for_send
    real_mark_sent = inbox.mark_sent
    real_inbox_purge = inbox.maybe_purge_async
    real_checkout_purge = checkout_attempts.maybe_purge_async

    def forbid_claim(update_id):
        raise AssertionError('webhook must use claim_for_send, not claim')

    def forbid_begin_send(update_id):
        raise AssertionError('webhook must use claim_for_send, not begin_send')

    def spy_claim_for_send(update_id):
        events.append('claim_for_send')
        return real_claim_for_send(update_id)

    def spy_mark_sent(update_id):
        events.append('mark_sent')
        return real_mark_sent(update_id)

    threads = []

    def spy_inbox_purge():
        events.append('inbox_maybe_purge_async')
        t = real_inbox_purge()
        if t is not None:
            threads.append(t)
        return t

    def spy_checkout_purge():
        events.append('checkout_maybe_purge_async')
        t = real_checkout_purge()
        if t is not None:
            threads.append(t)
        return t

    monkeypatch.setattr(inbox, 'claim', forbid_claim)
    monkeypatch.setattr(inbox, 'begin_send', forbid_begin_send)
    monkeypatch.setattr(inbox, 'claim_for_send', spy_claim_for_send)
    monkeypatch.setattr(inbox, 'mark_sent', spy_mark_sent)
    monkeypatch.setattr(inbox, 'maybe_purge_async', spy_inbox_purge)
    monkeypatch.setattr(checkout_attempts, 'maybe_purge_async', spy_checkout_purge)

    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user)
    store.save(user, PendingConnection('synthetic', None, expires_at=2000000000))
    client = TestClient(create_app(
        'secret',
        PendingConnections(user),
        store,
        inbox=inbox,
        outbound=lambda action: events.append(action['method']),
        checkout_attempts=checkout_attempts,
    ))
    update = update_for(user)
    response = client.post(
        '/telegram/webhook',
        headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'},
        json=update,
    )
    assert response.status_code == 200
    for t in threads:
        t.join(timeout=5)
        assert not t.is_alive()
    assert events == [
        'claim_for_send',
        'sendMessage',
        'mark_sent',
        'inbox_maybe_purge_async',
        'checkout_maybe_purge_async',
    ]
    with psycopg.connect(local_test_dsn) as conn:
        state = conn.execute(
            'SELECT state FROM grocer_telegram_inbox WHERE update_id = %s',
            (update['update_id'],),
        ).fetchone()[0]
    assert state == 'sent'
