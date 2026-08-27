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
def test_address_callback_acknowledged_before_search_and_result_sent(local_test_dsn, monkeypatch, expired):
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
    monkeypatch.setattr('urllib.request.OpenerDirector.open', open_synthetic)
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
    callback = {'update_id': randbits(62), 'callback_query': {'id': 'synthetic', 'from': {'id': user},
                'message': {'chat': {'id': user, 'type': 'private'}}, 'data': key}}
    assert client.post('/telegram/webhook', headers=headers, json=callback).status_code == 200
    assert events[-3:] == ['answerCallbackQuery', 'search', 'sendMessage']
    assert 'Milk' in sent[-1]['text'] and '500 ml' in sent[-1]['text'] and '28' in sent[-1]['text']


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


def test_synthetic_hosted_telegram_requires_explicit_transport(local_test_dsn):
    from cryptography.fernet import Fernet

    from app.hosted import create_app
    sent = []
    app = create_app('secret', database_url=local_test_dsn, encryption_key=Fernet.generate_key(),
                     allowed_user_id=123, synthetic_telegram=True, telegram_outbound=sent.append)
    response = TestClient(app).post('/telegram/webhook', headers={'X-Telegram-Bot-Api-Secret-Token': 'secret'}, json=update_for(123))
    assert response.status_code == 200
    assert len(sent) == 1


@pytest.mark.parametrize('production', [False, True])
def test_complete_synthetic_hosted_journey(local_test_dsn, monkeypatch, production):
    import io
    import json
    import re
    from urllib.parse import parse_qs, urlsplit

    import app.instamart_client as provider
    from app.hosted import create_app

    def open_synthetic(_self, request, timeout):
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
    monkeypatch.setattr('urllib.request.OpenerDirector.open', open_synthetic)
    monkeypatch.setattr(provider, '_LAST_CALL', 0.0)
    user = randbits(52) + 1
    sent = []
    exchange = lambda *args: PendingConnection('synthetic', None, expires_at=2000000000)
    if production:
        from app.production import create_production_app
        config = {'GROCER_HOSTED_ENABLED': '1', 'GROCER_WEBHOOK_SECRET': 'secret',
                  'GROCER_DATABASE_URL': local_test_dsn, 'GROCER_ENCRYPTION_KEY': Fernet.generate_key().decode(),
                  'GROCER_TELEGRAM_USER_ID': str(user), 'GROCER_CLIENT_ID': 'synthetic',
                  'GROCER_CALLBACK_URL': 'https://example.test/oauth/callback',
                  'GROCER_REGISTERED_CALLBACK_URL': 'https://example.test/oauth/callback',
                  'GROCER_BOT_USERNAME': 'ExampleBot', 'GROCER_TELEGRAM_TOKEN': '123:synthetic',
                  'GROCER_CALLBACK_VERIFIED': '1', 'GROCER_LOGGING_VERIFIED': '1', 'GROCER_SINGLE_PROCESS': '1'}
        app = create_production_app(config, token_exchange=exchange, outbound=sent.append)
    else:
        app = create_app('secret', database_url=local_test_dsn, encryption_key=Fernet.generate_key(),
                         allowed_user_id=user, synthetic_telegram=True, telegram_outbound=sent.append,
                         synthetic_signin=True, client_id='synthetic', redirect_uri='https://example.test/oauth/callback',
                         bot_username='ExampleBot', token_exchange=exchange)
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
    assert sent[-2]['method'] == 'answerCallbackQuery'
    assert sent[-1]['method'] == 'sendMessage' and 'Milk' in sent[-1]['text'] and '28' in sent[-1]['text']
