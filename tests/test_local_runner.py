import os
import time
from urllib.error import HTTPError

import pytest
from cryptography.fernet import Fernet

from app.local_runner import load_config, polling_error_category


def test_polling_error_category_does_not_expose_token_or_url():
    error = HTTPError('https://example.test/botSECRET/sendMessage', 400, 'SECRET', {}, None)
    assert polling_error_category(error) == 'HTTPError (HTTP 400)'


def test_local_runner_rejects_nonlocal_database_and_missing_live_opt_in(monkeypatch):
    monkeypatch.setenv('GROCER_LOCAL_DATABASE_URL', 'host=example.test dbname=grocer_test')
    monkeypatch.setenv('GROCER_LOCAL_ENCRYPTION_KEY', Fernet.generate_key().decode('ascii'))
    monkeypatch.setenv('TELEGRAM_ALLOWED_USER_ID', '123')
    monkeypatch.setenv('TELEGRAM_BOT_TOKEN', 'synthetic-token')
    monkeypatch.setenv('TELEGRAM_BOT_USERNAME', 'ExampleBot')
    monkeypatch.setenv('SWIGGY_CLIENT_ID', 'synthetic-client')
    monkeypatch.setenv('GROCER_LOCAL_PORT', '8765')
    monkeypatch.setenv('GROCER_LOCAL_CHECKPOINT', 'synthetic-checkpoint')
    monkeypatch.delenv('GROCER_LOCAL_LIVE_TEST', raising=False)
    with pytest.raises(ValueError):
        load_config()
    monkeypatch.setenv('GROCER_LOCAL_LIVE_TEST', '1')
    with pytest.raises(ValueError):
        load_config()


def test_stale_polling_checkpoint_stops_before_connecting(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    scratch = tmp_path / '.scratch'
    scratch.mkdir()
    checkpoint = scratch / 'updates'
    checkpoint.write_text('1\n')
    old = time.time() - 6 * 24 * 60 * 60
    os.utime(checkpoint, (old, old))
    settings = {'GROCER_LOCAL_DATABASE_URL': 'host=127.0.0.1 dbname=grocer_test',
                'GROCER_LOCAL_ENCRYPTION_KEY': Fernet.generate_key().decode('ascii'),
                'TELEGRAM_ALLOWED_USER_ID': '123', 'TELEGRAM_BOT_TOKEN': 'synthetic-token',
                'TELEGRAM_BOT_USERNAME': 'ExampleBot', 'SWIGGY_CLIENT_ID': 'synthetic-client',
                'GROCER_LOCAL_PORT': '8765', 'GROCER_LOCAL_CHECKPOINT': str(checkpoint),
                'GROCER_LOCAL_LIVE_TEST': '1'}
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('PGHOSTADDR', '203.0.113.1')
    monkeypatch.setenv('GROCER_LOCAL_CHECKPOINT', str(scratch / 'fresh'))
    from psycopg.conninfo import conninfo_to_dict
    assert conninfo_to_dict(load_config()[0])['hostaddr'] == '127.0.0.1'
    monkeypatch.setenv('GROCER_LOCAL_CHECKPOINT', str(checkpoint))
    with pytest.raises(ValueError, match='checkpoint'):
        load_config()
