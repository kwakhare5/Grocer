import hashlib
import hmac
import json
import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import psycopg
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.main import create_app
from app.pending import PendingStore


@pytest.fixture
def database():
    name = "grocer-test-" + uuid.uuid4().hex
    subprocess.run(
        ["docker", "run", "--detach", "--rm", "--name", name,
         "--network", "bridge", "--tmpfs", "/var/lib/postgresql/data",
         "-p", "127.0.0.1::5432", "-e", "POSTGRES_PASSWORD=synthetic-test-only",
         "postgres:16-alpine"], check=True, capture_output=True,
    )
    try:
        port = subprocess.check_output(["docker", "port", name, "5432/tcp"], text=True).strip().rsplit(":", 1)[1]
        dsn = f"host=127.0.0.1 port={port} dbname=postgres user=postgres password=synthetic-test-only"
        for _ in range(60):
            try:
                conn = psycopg.connect(dsn)
                break
            except psycopg.OperationalError:
                time.sleep(0.5)
        else:
            pytest.fail("Disposable PostgreSQL did not start")
        with conn:
            conn.execute(Path("migrations/pending_credentials.sql").read_text())
            conn.execute(Path("migrations/whatsapp_linking.sql").read_text())
        yield dsn
    finally:
        subprocess.run(["docker", "rm", "-f", name], check=True, capture_output=True)


def test_pending_credentials_are_encrypted_and_expire(database):
    key = Fernet.generate_key()
    store = PendingStore(database, key)
    store.save("synthetic-session", "synthetic-reference", {"access_token": "synthetic-secret"}, 1300)
    with psycopg.connect(database) as conn:
        row = conn.execute("SELECT encrypted_payload FROM pending_credentials").fetchone()
    assert b"synthetic-secret" not in bytes(row[0])
    assert store.reference("synthetic-session", 1299) == "synthetic-reference"
    assert store.reference("synthetic-session", 1300) is None
    assert PendingStore(database, Fernet.generate_key()).reference("synthetic-session", 1299) is None


def test_cleanup_removes_only_expired_pending_connections(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('expired', 'expired-reference', {'access_token': 'expired-token'}, now - 60)
    store.save('current', 'current-reference', {'access_token': 'current-token'}, now + 3600)
    env = os.environ.copy()
    env['DATABASE_URL'] = database
    denied = subprocess.run(['python', '-m', 'app.cleanup_pending'], env=env,
                            capture_output=True, text=True, check=False)
    assert denied.returncode == 2
    with psycopg.connect(database) as conn:
        assert conn.execute('SELECT count(*) FROM pending_credentials').fetchone() == (2,)
    result = subprocess.run(['python', '-m', 'app.cleanup_pending', '--execute'], env=env,
                            capture_output=True, text=True, check=True)
    assert result.stdout.strip() == 'Expired pending sign-ins removed: 1'
    result = subprocess.run(['python', '-m', 'app.cleanup_pending', '--execute'], env=env,
                            capture_output=True, text=True, check=True)
    assert result.stdout.strip() == 'Expired pending sign-ins removed: 0'
    with psycopg.connect(database) as conn:
        assert conn.execute('SELECT count(*) FROM pending_credentials').fetchone() == (1,)
    assert store.reference('current', now) == 'current-reference'


def test_pending_handoff_opens_whatsapp_without_linking(database, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv('DATABASE_URL', database)
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', key.decode())
    PendingStore(database, key).save(
        'synthetic-session', 'synthetic-reference', {'access_token': 'synthetic-secret'}, time.time() + 300
    )
    client = TestClient(create_app(), base_url='https://testserver')
    client.cookies.set('grocer_pending', 'synthetic-session')
    response = client.get('/connect/pending')
    assert response.status_code == 200
    assert 'https://wa.me/?' in response.text
    assert 'synthetic-reference' in response.text
    assert 'synthetic-secret' not in response.text
    assert 'not linked' in response.text
    other = TestClient(create_app(), base_url='https://testserver')
    assert other.get('/connect/pending').status_code == 404
    PendingStore(database, key).save(
        'expired-session', 'expired-reference', {'access_token': 'expired-secret'}, time.time() - 1
    )
    other.cookies.set('grocer_pending', 'expired-session')
    assert other.get('/connect/pending').status_code == 404


def test_neon_cleanup_function_rejects_public_requests_and_removes_expired(database):
    now = time.time()
    store = PendingStore(database, Fernet.generate_key())
    store.save('expired', 'old', {'access_token': 'old'}, now - 60)
    store.save('current', 'new', {'access_token': 'new'}, now + 3600)
    port = psycopg.conninfo.conninfo_to_dict(database)['port']
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {'PATH', 'SYSTEMROOT', 'TEMP', 'TMP'}}
    env['DATABASE_URL'] = f'postgresql://postgres:synthetic-test-only@127.0.0.1:{port}/postgres'
    script = """
import handler from './neon-cleanup/index.mjs';
const request = headers => new Request('http://localhost/', { method: 'POST', headers });
if ((await handler.fetch(request({}))).status !== 401) process.exit(2);
if ((await handler.fetch(request({'x-neon-trigger-invocation-id': 'synthetic'}))).status !== 200) process.exit(3);
if ((await handler.fetch(request({'x-neon-trigger-invocation-id': 'synthetic'}))).status !== 200) process.exit(4);
process.exit(0);
"""
    result = subprocess.run(['node', '--input-type=module', '-e', script], env=env,
                            capture_output=True, text=True, timeout=20, check=False)
    assert result.returncode == 0, result.stderr
    with psycopg.connect(database) as conn:
        assert conn.execute('SELECT count(*) FROM pending_credentials').fetchone() == (1,)
    assert store.reference('current', now) == 'new'


def test_link_requires_current_sender_button_and_cannot_be_replayed(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('session', 'reference', {'access_token': 'synthetic-access'}, now + 300)
    assert store.begin_confirmation('reference', 'sender-a', 'button-a', now + 120)
    assert not store.confirm('sender-b', 'button-a')
    assert store.connection('sender-a') is None
    assert store.confirm('sender-a', 'button-a')
    assert not store.confirm('sender-a', 'button-a')
    assert store.connection('sender-a') == {'access_token': 'synthetic-access'}
    with psycopg.connect(database) as conn:
        row = conn.execute('SELECT * FROM linked_credentials').fetchone()
    assert 'synthetic-access' not in repr(row)
    assert 'sender-a' not in repr(row)


def test_simultaneous_duplicate_taps_link_only_once(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('session', 'reference', {'access_token': 'test'}, now + 300)
    assert store.begin_confirmation('reference', 'sender', 'button', now + 120)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: store.confirm('sender', 'button'), range(2)))
    assert sorted(results) == [False, True]
    assert store.connection('sender') == {'access_token': 'test'}


def test_expired_reconnect_does_not_replace_connection(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('first', 'first-reference', {'access_token': 'first-token'}, now + 300)
    assert store.begin_confirmation('first-reference', 'sender', 'first-button', now + 120)
    assert store.confirm('sender', 'first-button')
    store.save('second', 'second-reference', {'access_token': 'second-token'}, now + 300)
    assert store.begin_confirmation('second-reference', 'sender', 'expired-button', now - 1) is False
    assert not store.confirm('sender', 'expired-button')
    assert store.connection('sender') == {'access_token': 'first-token'}


def test_duplicate_inbound_message_does_not_create_another_button(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('session', 'reference', {'access_token': 'test'}, now + 300)
    assert store.begin_confirmation('reference', 'sender', 'button-1', now + 120, message_id='message-1')
    assert not store.begin_confirmation('reference', 'sender', 'button-2', now + 120, message_id='message-1')
    assert not store.confirm('sender', 'button-2')
    assert store.confirm('sender', 'button-1')


def test_only_latest_button_works_even_if_an_old_message_is_redelivered(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('session', 'reference', {'access_token': 'test'}, now + 300)
    assert store.begin_confirmation('reference', 'sender', 'first-button', now + 120, message_id='first-message')
    assert store.begin_confirmation('reference', 'sender', 'latest-button', now + 120, message_id='latest-message')
    assert not store.begin_confirmation('reference', 'sender', 'duplicate-button', now + 120, message_id='first-message')
    assert not store.confirm('sender', 'first-button')
    assert not store.confirm('sender', 'duplicate-button')
    assert store.confirm('sender', 'latest-button')


def test_new_reconnect_invalidates_older_button_for_same_sender(database):
    store = PendingStore(database, Fernet.generate_key())
    now = time.time()
    store.save('first', 'first-reference', {'access_token': 'first'}, now + 300)
    store.save('second', 'second-reference', {'access_token': 'second'}, now + 300)
    assert store.begin_confirmation('first-reference', 'sender', 'first-button', now + 120, message_id='first')
    assert store.begin_confirmation('second-reference', 'sender', 'second-button', now + 120, message_id='second')
    assert not store.confirm('sender', 'first-button')
    assert store.confirm('sender', 'second-button')
    assert store.connection('sender') == {'access_token': 'second'}


def test_signed_button_links_only_the_intended_sender(database, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv('DATABASE_URL', database)
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', key.decode())
    monkeypatch.setenv('META_APP_SECRET', 'synthetic-app-secret')
    monkeypatch.setenv('META_PHONE_NUMBER_ID', 'synthetic-phone-id')
    store = PendingStore(database, key)
    now = time.time()
    store.save('session', 'reference', {'access_token': 'synthetic-access'}, now + 300)
    assert store.begin_confirmation('reference', 'sender-a', 'button-a', now + 120)

    def event(sender):
        payload = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
            'field': 'messages', 'value': {
                'messaging_product': 'whatsapp', 'metadata': {'phone_number_id': 'synthetic-phone-id'},
                'messages': [{'from': sender, 'id': 'synthetic-message-id', 'type': 'interactive',
                              'interactive': {'type': 'button_reply', 'button_reply': {'id': 'button-a'}}}],
            },
        }]}]}
        body = json.dumps(payload).encode()
        signature = 'sha256=' + hmac.new(b'synthetic-app-secret', body, hashlib.sha256).hexdigest()
        return body, {'X-Hub-Signature-256': signature}

    client = TestClient(create_app())
    body, headers = event('sender-b')
    assert client.post('/webhook', content=body, headers=headers).status_code == 200
    assert store.connection('sender-a') is None
    body, headers = event('sender-a')
    assert client.post('/webhook', content=body, headers=headers).status_code == 200
    assert store.connection('sender-a') == {'access_token': 'synthetic-access'}
    assert client.post('/webhook', content=body, headers=headers).status_code == 200


def test_uncertain_button_send_is_not_retried_on_duplicate_delivery(database, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv('DATABASE_URL', database)
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', key.decode())
    monkeypatch.setenv('META_APP_SECRET', 'synthetic-app-secret')
    monkeypatch.setenv('META_PHONE_NUMBER_ID', '12345')
    monkeypatch.setenv('META_SEND_ENABLED', 'true')
    monkeypatch.setenv('META_ACCESS_TOKEN', 'synthetic-token')
    monkeypatch.setenv('META_GRAPH_VERSION', 'v21.0')
    PendingStore(database, key).save('session', 'reference', {'access_token': 'test'}, time.time() + 300)
    calls = []

    def failed_boundary(request):
        calls.append(request)
        raise httpx.ReadTimeout('uncertain outcome', request=request)

    event = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
        'field': 'messages', 'value': {'metadata': {'phone_number_id': '12345'}, 'messages': [{
            'from': 'synthetic-sender', 'id': 'synthetic-message', 'type': 'text',
            'text': {'body': 'Grocer connect reference'},
        }]},
    }]}]}
    body = json.dumps(event).encode()
    signature = 'sha256=' + hmac.new(b'synthetic-app-secret', body, hashlib.sha256).hexdigest()
    client = TestClient(create_app(transport=httpx.MockTransport(failed_boundary)))
    for _ in range(2):
        assert client.post('/webhook', content=body, headers={'X-Hub-Signature-256': signature}).status_code == 200
    assert len(calls) == 1
    sent = json.loads(calls[0].content)
    assert sent['to'] == 'synthetic-sender'
    button = sent['interactive']['action']['buttons'][0]['reply']['id']
    event['entry'][0]['changes'][0]['value']['messages'] = [{
        'from': 'synthetic-sender', 'id': 'synthetic-reply', 'type': 'interactive',
        'interactive': {'type': 'button_reply', 'button_reply': {'id': button}},
    }]
    body = json.dumps(event).encode()
    signature = 'sha256=' + hmac.new(b'synthetic-app-secret', body, hashlib.sha256).hexdigest()
    restarted = TestClient(create_app(transport=httpx.MockTransport(failed_boundary)))
    assert restarted.post('/webhook', content=body, headers={'X-Hub-Signature-256': signature}).status_code == 200
    assert PendingStore(database, key).connection('synthetic-sender') == {'access_token': 'test'}


def test_confirmation_send_is_disabled_by_default(database, monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv('DATABASE_URL', database)
    monkeypatch.setenv('SWIGGY_PENDING_ENCRYPTION_KEY', key.decode())
    monkeypatch.setenv('META_APP_SECRET', 'synthetic-app-secret')
    monkeypatch.setenv('META_PHONE_NUMBER_ID', '12345')
    monkeypatch.delenv('META_SEND_ENABLED', raising=False)
    store = PendingStore(database, key)
    store.save('session', 'reference', {'access_token': 'test'}, time.time() + 300)
    event = {'object': 'whatsapp_business_account', 'entry': [{'changes': [{
        'field': 'messages', 'value': {'metadata': {'phone_number_id': '12345'}, 'messages': [{
            'from': 'synthetic-sender', 'id': 'synthetic-message', 'type': 'text',
            'text': {'body': 'Grocer connect reference'},
        }]},
    }]}]}
    body = json.dumps(event).encode()
    signature = 'sha256=' + hmac.new(b'synthetic-app-secret', body, hashlib.sha256).hexdigest()
    assert TestClient(create_app()).post('/webhook', content=body,
                                         headers={'X-Hub-Signature-256': signature}).status_code == 503
    with psycopg.connect(database) as conn:
        assert conn.execute('SELECT count(*) FROM confirmation_buttons').fetchone() == (0,)
