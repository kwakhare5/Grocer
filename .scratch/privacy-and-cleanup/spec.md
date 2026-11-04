# Privacy and Data Cleanup (Phase 6)

## Problem Statement

Grocer is ready for single-user everyday shopping, but three small privacy and cleanup gaps remain before moving into real-money checkout (Phase 7):

1. The Telegram update-deduplication table (`grocer_telegram_inbox`) grows forever with no 24-hour purge.
2. Confirmed `/disconnect` removes the encrypted Swiggy connection from Postgres and clears the **Active Address**, but leaves in-memory shopping choices, cart-action timers, and the Swiggy MCP session cache behind until expiry or restart; pending sign-in attempts also only prune lazily when a new sign-in starts.
3. The live Privacy Policy page and landing page claim temporary address and order snapshots are wiped after 24 hours, without mentioning that addresses and orders stay strictly in memory (10-minute expiry) and that Telegram update IDs are kept transiently for duplicate prevention. There is also no single data inventory doc, and Phase 6's title in the ticket roadmap still mentions "more users" even though the pilot is single-user only.

## Solution

Keep Phase 6 minimal, free-tier, and strictly single-user — zero new dependencies, zero database schema changes, and no new external scheduler/cron service yet:

1. **Data inventory & honest privacy copy:** Record every persisted table (including the untouched legacy table) and every in-memory store with fields, PII status, purpose, retention, and deletion trigger. Update the Privacy Policy and landing page wording so they match reality, and align the roadmap title to single-user privacy and data cleanup.
2. **Automatic 24-hour inbox cleanup:** Add a best-effort purge removing Telegram update-claim records older than 24 hours. Run it on server startup and opportunistically (throttled) when new updates are claimed, so cleanup never blocks real messages or fails tests without a live database.
3. **Complete in-memory wipe on disconnect and reconnect:** Extend confirmed `/disconnect` and account reconnect to immediately cancel active shopping/cart timers and clear in-memory product choices, cart choices, **Active Address**, and the Swiggy session cache — while proving DB failure handling stays visible and safe.
4. **Active expiry for sign-in attempts:** Evict expired sign-in attempts on a 10-minute background timer (matching existing pending-connection and disconnect timers) instead of waiting for the next sign-in request.
5. **Local + live verification and pre-Phase-7 reminder:** Prove every cleanup and failure path locally against disposable PostgreSQL, then with separate operator approval verify live `/disconnect` removes the encrypted connection row in Neon (redacted count `0` only) and record the honest idle-cleanup limit and pre-Phase-7 key-rotation gate.

## User Stories

1. As a pilot operator, I want a single concise data inventory listing every database table and in-memory store, its fields, whether it contains personal data, its purpose, retention limit, and deletion trigger, so that I can verify what Grocer actually keeps.
2. As a shopper reading the Privacy Policy or landing page, I want accurate plain-English descriptions of what is stored (encrypted Swiggy connection until disconnect, numeric Telegram update IDs purged after 24 hours, address/order prompts kept in memory only for up to 10 minutes), so that public claims match actual behavior.
3. As a pilot operator, I want the legacy `pending_credentials` table in Neon documented as untouched rather than modified or deleted without separate approval.
4. As a pilot operator, I want Telegram update-claim records older than 24 hours automatically deleted on startup and opportunistically on incoming updates, so that the table does not grow indefinitely without adding paid services or external schedulers.
5. As a shopper, I want a cleanup database hiccup to never prevent my incoming Telegram message from being processed.
6. As a shopper, I want confirming `/disconnect` to delete my encrypted **Confirmed Connection** and immediately clear my **Active Address**, pending shopping/cart prompts, background timers, and cached Swiggy MCP session metadata.
7. As a shopper, I want reconnecting a Swiggy account to clear prior in-memory shopping prompts, **Active Address**, and cached Swiggy session metadata so stale state never leaks across connections.
8. As a shopper, I want a failed or stale `/disconnect` confirmation to visibly tell me disconnection was not confirmed and never falsely claim success or wipe the live connection.
9. As a pilot operator, I want expired sign-in attempts cleared automatically after 10 minutes by a background timer even when no new sign-in starts, matching **Pending Connection** and disconnect confirmations.
10. As a pilot operator, I want the ticket roadmap to reflect that Phase 6 is single-user privacy and data cleanup only (no multi-user or invitations).
11. As a pilot operator, I want live proof recorded in `STATUS.md` (with redacted counts only and zero personal data or secrets) showing `/disconnect` deletes the stored connection row, plus an explicit reminder to rotate the four previously shared keys before enabling Phase 7 checkout.

## Implementation Decisions

- **Single-user pilot only:** No multi-user support, invitations, account separation changes, or schema migrations. Keep `LIVE_CHECKOUT_ENABLED=false`.
- **No external cron/GitHub Actions workflow in Phase 6:** Because addresses and order snapshots are never persisted in Postgres (they live only in memory and expire in 10 minutes or on restart), only numeric Telegram update IDs (`grocer_telegram_inbox`) remain in Postgres past 24 hours. Best-effort startup + throttled on-claim cleanup handles that with zero new infrastructure. Document honestly that if zero messages arrive and the server does not restart for over 24 hours, old numeric IDs wait until the next wake-up or message.
- **Inbox 24-hour purge contract:**
  - Expose an explicit purge method on the Telegram inbox store taking an `older_than_hours=24` default (strictly positive integer/number validation, parameterized timestamp cutoff).
  - Run a throttled best-effort purge inside update claiming (at most once per hour per process via monotonic clock, catching database/connection errors so claiming is never blocked).
  - Register a best-effort startup purge in the hosted FastAPI lifespan (catching database/OS errors so startup never crashes during cold starts or synthetic tests with an unused DSN).
  - Return only the deleted row count; never touch `grocer_confirmed_connections` or `pending_credentials`.
- **Disconnect & reconnect in-memory wipe:**
  - Add a single reset method on the shopping coordinator that cancels any active address/cart choice timers and clears pending choices, cart choices, cart timers, and the **Active Address**, then clears the Swiggy MCP session cache.
  - Invoke that reset on confirmed `/disconnect` (only when deletion succeeds) and immediately after saving a new **Confirmed Connection**.
  - Leave failed or stale disconnect confirmations unchanged with visible user-facing error responses.
- **Sign-in attempt active timer:**
  - Mirror the existing daemon `threading.Timer` pattern used by pending connections and disconnect requests so each new sign-in attempt schedules its own 10-minute eviction, cancelling the timer cleanly on consumption and removing the entry cleanly if timer start fails.
- **Documentation & copy alignment:**
  - Create a standalone concise data inventory document linked from `STATUS.md` (keeping `GLOSSARY.md` free of implementation details).
  - Tighten Privacy Policy and landing-page statements so they accurately reflect memory-only address/order prompts (10-minute expiry), encrypted connection storage until disconnect, and 24-hour purge of Telegram update IDs.
  - Rename the Phase 6 entry in `BUILD-TICKETS.md` to drop "more users" and record the pre-Phase-7 key-rotation gate (four secrets noted in `STATUS.md`).
- **Legacy database safety:** Never alter, migrate, or delete rows from `pending_credentials` or touch applied migration history.

## Testing Decisions

- **Good tests verify external behavior only:** assert database row presence/absence on disposable local PostgreSQL, returned HTTP/Telegram responses, timer eviction without triggering a new request, and failure visibility without mocking project modules or databases.
- **Modules and seams tested:**
  - **Telegram inbox boundary** (disposable local PostgreSQL): rows older than 24 hours are purged; recent rows remain intact; throttled cleanup inside claim runs safely and ignores transient purge failures without blocking claims.
  - **Hosted app factory / lifespan boundary**: startup purge runs best-effort and never breaks tests configured with an unused DSN.
  - **Webhook disconnect & reconnect boundary** (disposable local PostgreSQL + synthetic outbound/Swiggy): confirmed `/disconnect` deletes the row and clears **Active Address**, choices, timers, and cached MCP session; DB failure on delete shows an honest error and preserves state; stale/replayed/wrong-sender buttons are rejected; reconnect resets prior in-memory shopping state.
  - **Sign-in attempts boundary**: expired attempt is evicted after its lifetime without calling start again; consumed attempt cancels cleanly; timer-start failure leaves no dangling entry.
  - **Static site check**: existing website tests continue passing with updated accurate privacy wording.
  - **Live proof (separate approval required):** After local green, deploy only if approved, run one live `/disconnect` check confirming redacted Neon row count `0`, note optional reconnect, and record dated results in `STATUS.md`.

## Out of Scope

- Multi-user accounts, invitations, or per-user isolation changes.
- External scheduled jobs (GitHub Actions cron, Render cron, or Neon triggers).
- Modifying or dropping legacy `pending_credentials` or adding new database migrations/indexes.
- Rotating secrets automatically (Karan rotates the four keys directly on provider dashboards before Phase 7).
- Checkout, payments, or enabling `LIVE_CHECKOUT_ENABLED`.
- New Python dependencies.

## Further Notes

- Domain terms follow `GLOSSARY.md`: **Confirmed Connection**, **Pending Connection**, **Active Address**, **Order Lookup**.
- Pre-Phase-7 security gate (tracked in `STATUS.md` and `docs/data-inventory.md`): rotate `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, and `GROCER_TELEGRAM_TOKEN` before enabling live checkout.
- Local disposable PostgreSQL container must be running before DB-backed tests execute.
