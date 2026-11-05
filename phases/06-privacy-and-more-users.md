# Phase 6: Privacy and data cleanup

**Draft: grill and approve this phase before building.** Single-user pilot only (multi-user and invitations skipped by decision). Basic privacy and disconnect apply from Phase 1.

## Ordered checklist

- [x] **Inventory data:** List actual stored data, purpose and retention (`docs/data-inventory.md`: `grocer_confirmed_connections`, `grocer_telegram_inbox`, untouched legacy `pending_credentials`, and all in-memory stores).
- [x] **Disconnect:** Proved live `/disconnect` in `@Grocerr_bot` removes the stored encrypted connection (`grocer_confirmed_connections`: `1` -> `0` in Neon), plus local synthetic full in-memory wipe, failure, and replay tests.
- [x] **Time-limited data:** Addresses/orders are memory-only (10-min timers, never stored in Postgres), `SignInAttempts` uses a 10-min daemon timer, and `grocer_telegram_inbox` purges rows >24h on startup and throttled on claim (numeric update IDs wait until next wake-up/message when idle past 24h).
- [x] **Hosted verification:** Deployed `67e8355` to Vercel and Render (`dep-dcmhbtoae00c73ddkkc0`), verified automatic Neon startup purge (`23` -> `14`, `older_than_24h`: `9` -> `0`), and verified live disconnect deletion (`1` -> `0`) without modifying `pending_credentials`.

## Open for grilling

Decide retention details, cleanup verification, and deletion proof. Never test against the pilot database.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
