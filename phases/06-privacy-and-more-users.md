# Phase 6: Privacy and data cleanup

**Draft: grill and approve this phase before building.** Single-user pilot only (multi-user and invitations skipped by decision). Basic privacy and disconnect apply from Phase 1.

## Ordered checklist

- [ ] **Inventory data:** List actual stored data, purpose and retention (`grocer_confirmed_connections`, `grocer_telegram_inbox`, and any future snapshot tables).
- [ ] **Disconnect:** Prove live `/disconnect` removes the stored encrypted connection on confirmation and handles failure visibly.
- [ ] **Time-limited data:** Prove expiry and cleanup of any temporarily stored addresses and order snapshots within 24 hours, including when no new messages arrive.
- [ ] **Hosted verification:** Verify cleanup runs on the hosted setup without touching existing pilot data unless approved.

## Open for grilling

Decide retention details, cleanup verification, and deletion proof. Never test against the pilot database.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
