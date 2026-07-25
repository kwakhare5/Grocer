"""Opt-in local pilot only; never use this runner with the pilot database."""

import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError

import psycopg
import uvicorn
from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.confirmed_connections import ConfirmedConnections
from app.local_polling_bridge import run_polling
from app.local_registration import register_local_client
from app.local_signin import create_local_app
from app.pending_connection import PendingConnections
from app.telegram_polling import ReplyPlanner, telegram_call
from app.telegram_webhook import create_app as create_telegram_app


def polling_error_category(error):
    if isinstance(error, HTTPError) and type(error.code) is int:
        return f'HTTPError (HTTP {error.code})'
    for kind in (TimeoutError, URLError, OSError, ValueError, TypeError):
        if isinstance(error, kind):
            return kind.__name__
    return 'Unexpected error'


def create_pilot_app(client_id, redirect_uri, bot_username, webhook_secret, pending, store):
    app = create_local_app(client_id, redirect_uri, pending, bot_username)
    app.mount('/internal', create_telegram_app(webhook_secret, pending, store, local_polling=True))
    return app


def load_config():
    if os.environ.get('GROCER_LOCAL_LIVE_TEST') != '1':
        raise ValueError('Local live test is not enabled')
    dsn = os.environ.get('GROCER_LOCAL_DATABASE_URL', '')
    info = conninfo_to_dict(dsn)
    if (info.get('host') != '127.0.0.1' or info.get('hostaddr', '127.0.0.1') != '127.0.0.1'
            or info.get('dbname') != 'grocer_test' or 'service' in info):
        raise ValueError('Only disposable local grocer_test storage is allowed')
    dsn = make_conninfo(dsn, hostaddr='127.0.0.1')
    key = os.environ.get('GROCER_LOCAL_ENCRYPTION_KEY', '').encode('ascii')
    Fernet(key)
    user_id = int(os.environ.get('TELEGRAM_ALLOWED_USER_ID', '0'))
    port = int(os.environ.get('GROCER_LOCAL_PORT', '0'))
    token = os.environ.get('TELEGRAM_BOT_TOKEN', '')
    username = os.environ.get('TELEGRAM_BOT_USERNAME', '')
    client_id = os.environ.get('SWIGGY_CLIENT_ID', '')
    checkpoint_value = os.environ.get('GROCER_LOCAL_CHECKPOINT', '')
    if (user_id <= 0 or not 1 <= port <= 65535 or not token or not username or not checkpoint_value
            or (not client_id and os.environ.get('GROCER_LOCAL_REGISTER_CLIENT') != '1')):
        raise ValueError('Missing local test configuration')
    checkpoint = Path(checkpoint_value).resolve()
    scratch = (Path.cwd() / '.scratch').resolve()
    if scratch not in checkpoint.parents:
        raise ValueError('Checkpoint must be inside .scratch')
    if checkpoint.exists():
        age = time.time() - checkpoint.stat().st_mtime
        if age < 0 or age > 5 * 24 * 60 * 60:
            raise ValueError('Local polling checkpoint is stale')
    return dsn, key, user_id, port, token, username, client_id, checkpoint


def main():
    dsn, key, user_id, port, token, username, client_id, checkpoint = load_config()
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(('127.0.0.1', port))
        sock.listen(128)
        with psycopg.connect(dsn, connect_timeout=5) as connection:
            row = connection.execute("SELECT to_regclass('public.grocer_confirmed_connections')").fetchone()
            if row is None or row[0] is None:
                raise ValueError('Disposable test database is not prepared')
        webhook = telegram_call(token, 'getWebhookInfo', {})
        if not isinstance(webhook, dict) or webhook.get('url') != '':
            raise ValueError('Polling requires a disabled Telegram webhook')
        redirect_uri = f'http://localhost:{port}/oauth/callback'
        if not client_id:
            client_id = register_local_client(redirect_uri)
        pending = PendingConnections(user_id)
        store = ConfirmedConnections(dsn, key, user_id)
        secret = secrets.token_urlsafe(32)
        app = create_pilot_app(client_id, redirect_uri, username, secret, pending, store)
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=['localhost', '127.0.0.1'])
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, access_log=False,
                                               log_level='warning', proxy_headers=False, ws='none'))

        def poll():
            while not server.started and not server.should_exit:
                time.sleep(0.05)
            if not server.started:
                return
            try:
                run_polling(token, ReplyPlanner(user_id, checkpoint), port, secret)
            except (URLError, OSError, TimeoutError, ValueError, TypeError) as exc:
                frames = []
                trace = exc.__traceback__
                while trace is not None:
                    path = Path(trace.tb_frame.f_code.co_filename)
                    if path.parent.name == 'app':
                        frames.append(f'{path.name}:{trace.tb_lineno}')
                    trace = trace.tb_next
                location = frames[-1] if frames else 'unknown location'
                print(f'Telegram polling stopped: {polling_error_category(exc)} at {location}.', file=sys.stderr, flush=True)
                server.should_exit = True

        threading.Thread(target=poll, daemon=True).start()
        print(f'Local pilot listening on http://localhost:{port}/', flush=True)
        server.run(sockets=[sock])
    finally:
        sock.close()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, UnicodeError, psycopg.Error):
        print('Local pilot could not start; check the local configuration.', file=sys.stderr)
        sys.exit(1)
