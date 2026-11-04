# Phase 6: Privacy and data cleanup

**Draft: grill and approve this phase before building.** Single-user pilot only (multi-user and invitations skipped by decision). Basic privacy and disconnect apply from Phase 1.

## Ordered checklist

- [x] **Inventory data:** List actual stored data, purpose and retention (`docs/data-inventory.md`: `grocer_confirmed_connections`, `grocer_telegram_inbox`, untouched legacy `pending_credentials`, and all in-memory stores).
- [ ] **Disconnect:** Prove live `/disconnect` removes the stored encrypted connection on confirmation (redacted Neon count `0`). Local synthetic delete, full in-memory wipe, failure, and replay tests passed; fresh live count check pending separate approval.
- [ ] **Time-limited data:** Prove expiry and cleanup of any temporarily stored addresses and order snapshots within 24 hours, including when no new messages arrive. Local proof done: addresses/orders are memory-only (10-min timers, never stored in Postgres), `SignInAttempts` now uses a 10-min daemon timer, and `grocer_telegram_inbox` purges rows >24h on startup and throttled on claim (numeric update IDs wait until next wake-up/message when idle past 24h).
- [ ] **Hosted verification:** Verify updated website/backend deploy and cleanup on the hosted setup without touching existing pilot data unless approved.

## Open for grilling

Decide retention details, cleanup verification, and deletion proof. Never test against the pilot database.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
