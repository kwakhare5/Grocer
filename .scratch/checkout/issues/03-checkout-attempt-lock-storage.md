# 03: Persistent non-PII checkout attempt lock storage

**What to build:** Add one minimal PostgreSQL migration (`003_checkout_attempts.sql`) and lock-store helper that persists non-PII checkout attempt state (`dispatched`, `uncertain`, `confirmed`, `failed`) across Render sleeps/restarts, blocks duplicate concurrent/unresolved attempts for the same Telegram user, and purges terminal rows older than 24 hours without touching active unresolved locks.

**Blocked by:** 01 (Temporary read-only checkout capability probe) — to confirm whether an opaque order reference/idempotency key exists.

**Status:** ready-for-agent

- [ ] Migration stores only non-PII fields (opaque attempt ID, Telegram user ID, cart fingerprint SHA-256, amount in paise, status, optional opaque Swiggy order ID, timestamps) — zero addresses, phones, item lists, tokens, or raw payloads.
- [ ] Atomic guard blocks creating a new attempt while any `dispatched` or `uncertain` row exists for the same Telegram user.
- [ ] Terminal transitions (`confirmed`, `failed`) persist cleanly and survive a simulated restart (fresh store instance against disposable local PostgreSQL).
- [ ] Cleanup purges `confirmed` and `failed` rows older than 24 hours while leaving unresolved `dispatched`/`uncertain` rows intact.
- [ ] Wired into existing startup + throttled hourly cleanup path; tested only on disposable local PostgreSQL (Neon migration waits for separate operator approval).
- [ ] Targeted pytest and Ruff pass locally.
