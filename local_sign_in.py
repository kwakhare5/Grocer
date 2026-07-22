"""Run the app's OAuth flow on loopback; never log callback query strings."""
import os
import socket
import threading
import time
import webbrowser

import httpx
import uvicorn

from app.main import create_app


def main() -> None:
    if os.getenv('SWIGGY_PENDING_CLEANUP_VERIFIED') != 'true':
        print('Local sign-in is disabled until pending-credential cleanup is verified.')
        return
    if not os.getenv('DATABASE_URL') or not os.getenv('SWIGGY_PENDING_ENCRYPTION_KEY'):
        print('Local sign-in requires configured encrypted pending storage.')
        return
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(('127.0.0.1', 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    redirect = f'http://localhost:{port}/oauth/callback'
    try:
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as client:
            response = client.post('https://mcp.swiggy.com/auth/register', json={
                'client_name': 'Grocer local sign-in',
                'redirect_uris': [redirect],
                'grant_types': ['authorization_code', 'refresh_token'],
                'response_types': ['code'],
                'token_endpoint_auth_method': 'none',
            })
            response.raise_for_status()
            registration = response.json()
            client_id = registration.get('client_id')
            if not isinstance(client_id, str) or not client_id or registration.get('redirect_uris') != [redirect]:
                print('Swiggy did not confirm the local callback.')
                return
        os.environ['SWIGGY_CLIENT_ID'] = client_id
        os.environ['SWIGGY_REDIRECT_URI'] = redirect
        os.environ['SWIGGY_OAUTH_ENABLED'] = 'true'
        os.environ['SWIGGY_CALLBACK_VERIFIED'] = 'true'
        os.environ['SWIGGY_CALLBACK_LOGGING_VERIFIED'] = 'true'
        server = uvicorn.Server(uvicorn.Config(create_app(local=True), access_log=False, log_level='warning'))

        def open_when_ready() -> None:
            while not server.started and not server.should_exit:
                time.sleep(0.1)
            if server.started:
                webbrowser.open(f'http://localhost:{port}/connect/start')

        threading.Thread(target=open_when_ready, daemon=True).start()
        print('Starting local app. Stop it with Ctrl+C when finished.', flush=True)
        server.run(sockets=[sock])
    except (httpx.HTTPError, ValueError):
        print('Swiggy registration failed; no credentials were printed.')
    finally:
        sock.close()


if __name__ == '__main__':
    main()
