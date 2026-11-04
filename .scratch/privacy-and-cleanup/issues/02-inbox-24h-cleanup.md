# 02: Automatic 24-hour Telegram inbox cleanup

**What to build:** Automatically purge `grocer_telegram_inbox` rows older than 24 hours on server startup and opportunistically (throttled) when updates are claimed, so the table stops growing indefinitely without new services, secrets, or schema changes.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] `TelegramInbox` exposes an explicit 24-hour purge method using a parameterized timestamp cutoff that validates its retention window, deletes only expired rows, and returns only the deleted count (never touching `grocer_confirmed_connections` or `pending_credentials`).
- [x] Update claiming triggers a throttled best-effort purge (at most once per hour per process using a monotonic clock) and swallows transient purge database errors so real message handling is never blocked.
- [x] The hosted app runs a best-effort startup purge in its FastAPI lifespan, swallowing database/OS errors so cold starts and tests using an unused DSN still succeed cleanly.
- [x] Tests against disposable local PostgreSQL prove rows older than 24 hours are removed, newer rows are kept, throttling avoids repeated deletes on back-to-back claims, and a purge failure does not break claiming or startup.
- [x] Targeted pytest and Ruff pass with zero schema changes and zero new dependencies.
