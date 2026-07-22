# Status

## Fresh implementation

The first phase is not complete. A local, no-action Meta webhook has been built; it does not establish a hosted connection or deliver shopping behavior. See `phases/01-first-journey.md` for the remaining tasks.

## 2026-12-21: local webhook checks

- `python -m pytest -q` -> `3 passed in 0.22s` (synthetic local requests).
- `python -m ruff check app tests` -> `All checks passed!`
- No hosted deployment, Meta callback change or real WhatsApp delivery was tested. FastAPI and Uvicorn dependency declaration was approved after these checks.

## 2026-12-20: historical evidence from the previous implementation

- The standalone local helper registered a client and completed a real sign-in: registration HTTP 201, token exchange HTTP 200, MCP initialize HTTP 200, tools/list HTTP 200; credentials were held in memory only. This did not connect the app.
- A verified-TLS read-only Neon connection returned `Read-only: on` and `Pending table exists: True`. No Neon rows were read or written and no migration was applied.
- Synthetic checks: `python -m pytest -q` -> `11 passed in 8.98s`; `python -m ruff check app tests local_sign_in.py` -> `All checks passed!`. The cleanup function rejects a request without its trigger header and removes only expired records in disposable PostgreSQL; platform header stripping and scheduled execution are not verified.
- Real local shared flow, using a disposable TLS PostgreSQL database: the user reported `Sign-in received`; a read-only query returned `Temporary pending credential rows: 1`. The local test app was stopped and the disposable database was removed. The temporary test does not prove hosted sign-in, durable linking or WhatsApp delivery.
- The previous app offered a number-free WhatsApp link with the pending reference; no message was sent. Hosted callback logging, registered hosted callback and scheduled cleanup are not verified. Live hosted sign-in remains disabled.
- WhatsApp confirmation, persistent linked credentials, refresh and failed-reconnect preservation have not been proven. No pilot data or hosted service was changed, and checkout was not enabled.
