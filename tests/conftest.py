import os

import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo


@pytest.fixture
def local_test_dsn(monkeypatch):
    dsn = os.environ.get('GROCER_TEST_DATABASE_URL')
    if not dsn:
        pytest.skip('Disposable PostgreSQL not configured')
    info = conninfo_to_dict(dsn)
    if (info.get('host') != '127.0.0.1' or info.get('hostaddr', '127.0.0.1') != '127.0.0.1'
            or info.get('dbname') != 'grocer_test' or 'service' in info):
        raise ValueError('Tests require the disposable local grocer_test database')
    safe_dsn = make_conninfo(dsn, hostaddr='127.0.0.1')
    monkeypatch.setenv('GROCER_TEST_DATABASE_URL', safe_dsn)
    return safe_dsn


@pytest.fixture(autouse=True)
def _reset_instamart_session_cache():
    from app.instamart_client import clear_session_cache

    clear_session_cache()
    yield
    clear_session_cache()


@pytest.fixture(autouse=True)
def _close_test_db_connections(monkeypatch):
    from app.db import SharedConnection

    created = []
    orig_init = SharedConnection.__init__

    def tracked_init(self, dsn):
        orig_init(self, dsn)
        created.append(self)

    monkeypatch.setattr(SharedConnection, '__init__', tracked_init)
    yield
    for db in created:
        db.close()
