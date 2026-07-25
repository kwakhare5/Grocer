import socket
import threading
import time
from urllib.error import HTTPError, URLError

import pytest
import uvicorn
from cryptography.fernet import Fernet

from app.confirmed_connections import ConfirmedConnections
from app.local_polling_bridge import forward_update, prepare_update, run_polling
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_polling import ReplyPlanner
from app.telegram_webhook import create_app


def test_polling_bridge_passes_update_to_authenticated_local_handler(tmp_path, local_test_dsn):
    pending = PendingConnections(123)
    reference = pending.add(PendingConnection(access_token='synthetic-token', refresh_token=None))

    app = create_app('synthetic-secret', pending, ConfirmedConnections(local_test_dsn, Fernet.generate_key(), 123), local_polling=True)
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(8)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='critical', access_log=False, ws='none'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        update = {'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + reference}}
        result = forward_update(port, 'synthetic-secret', update, '/telegram/webhook')
        assert result['method'] == 'sendMessage'
        assert result['chat_id'] == 123
        assert 'synthetic-token' not in str(result)
        other_reference = pending.add(PendingConnection(access_token='second-token', refresh_token=None))
        second = {'update_id': 7, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + other_reference}}
        checkpoint = tmp_path / 'updates'
        planner = ReplyPlanner(123, checkpoint)
        action = prepare_update(second, planner, port, 'synthetic-secret', '/telegram/webhook')
        assert action['method'] == 'sendMessage'
        assert forward_update(port, 'synthetic-secret', second, '/telegram/webhook') == action
        assert prepare_update(second, planner, port, 'synthetic-secret', '/telegram/webhook') is None
        assert prepare_update(second, ReplyPlanner(123, checkpoint), port, 'synthetic-secret', '/telegram/webhook') is None
        third_reference = pending.add(PendingConnection(access_token='third-token', refresh_token=None))
        third = {'update_id': 8, 'message': {'from': {'id': 123}, 'chat': {'id': 123, 'type': 'private'}, 'text': '/start ' + third_reference}}
        with pytest.raises(HTTPError):
            prepare_update(third, planner, port, 'incorrect-secret', '/telegram/webhook')
        assert planner.last_update_id == 7
        assert prepare_update(third, planner, port, 'synthetic-secret', '/telegram/webhook')['method'] == 'sendMessage'
        expired = {'update_id': 9, 'callback_query': {'id': 'synthetic-query', 'from': {'id': 123},
                   'message': {'chat': {'id': 123, 'type': 'private'}}, 'data': 'a_expired'}}
        reply = prepare_update(expired, planner, port, 'synthetic-secret', '/telegram/webhook')
        assert reply == {'method': 'sendMessage', 'chat_id': 123,
                         'text': 'That choice expired. Please search again.'}
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_polling_stops_without_exposing_token_when_provider_is_unavailable(monkeypatch, tmp_path, capsys):
    def offline(*_args, **_kwargs):
        raise URLError('offline')

    monkeypatch.setattr('urllib.request.OpenerDirector.open', offline)
    with pytest.raises(URLError):
        run_polling('synthetic-secret-token', ReplyPlanner(123, tmp_path / 'updates'), 12345, 'synthetic-webhook-secret')
    output = capsys.readouterr()
    assert 'synthetic-secret-token' not in output.out + output.err
