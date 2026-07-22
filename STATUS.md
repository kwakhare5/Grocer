# Status

## 2026-12-20: sign-in in progress

- The standalone local helper registered a client and completed a real sign-in: registration HTTP 201, token exchange HTTP 200, MCP initialize HTTP 200, tools/list HTTP 200; credentials were held in memory only. This did not connect the app.
- A verified-TLS read-only Neon connection returned `Read-only: on` and `Pending table exists: True`. No Neon rows were read or written and no migration was applied.
- Synthetic checks: `python -m pytest -q` -> `11 passed in 8.98s`; `python -m ruff check app tests local_sign_in.py` -> `All checks passed!`. The cleanup function rejects a request without its trigger header and removes only expired records in disposable PostgreSQL; platform header stripping and scheduled execution are not verified.
- Real local shared flow, using a disposable TLS PostgreSQL database: the user reported `Sign-in received`; a read-only query returned `Temporary pending credential rows: 1`. The local test app was stopped and the disposable database was removed. The temporary test does not prove hosted sign-in, durable linking or WhatsApp delivery.
- The app now offers a number-free WhatsApp link with the pending reference; no message was sent. Hosted callback logging, registered hosted callback and scheduled cleanup are not verified. Live hosted sign-in remains disabled.
- WhatsApp confirmation, persistent linked credentials, refresh and failed-reconnect preservation have not been proven. No pilot data or hosted service was changed, and checkout was not enabled.
