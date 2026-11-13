# 02: Reusable PostgreSQL connection helper

**What to build:** Replace opening a brand-new TLS PostgreSQL connection on every query with a tiny, thread-safe reusable connection helper (zero new dependencies), cutting DB handshake overhead across `ConfirmedConnections` and `TelegramInbox`.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] A small thread-safe helper manages one lazy `psycopg` connection with existing connect/statement timeouts, commits clean blocks, rolls back on errors, and reconnects once if a connection is closed/broken before a query executes (without blindly retrying uncertain writes).
- [x] `ConfirmedConnections` and `TelegramInbox` reuse the shared connection helper while preserving all existing single-winner claim, expiry, snapshot, and delete semantics.
- [x] Tests against disposable local PostgreSQL verify connection reuse across multiple queries and clean recovery after closing the underlying connection.
- [x] Targeted pytest and Ruff pass with zero new dependencies and zero schema changes.
