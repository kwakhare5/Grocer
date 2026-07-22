# Phase 6: Privacy and more users

**Draft: grill and approve this phase before building.** Basic privacy and disconnect apply from phase 1; this phase qualifies multiple users before invitations.

## Ordered checklist

- [ ] **Inventory data:** List actual stored data, purpose and retention; identify existing data that must not be touched without approval.
- [ ] **Isolate two users:** With disposable data, prove one sender cannot access or link the other user's connection or results; test reconnect and replay.
- [ ] **Disconnect:** Confirm before removing credentials. Local proof: intended connection is removed and another user's connection remains intact; failure is visible.
- [ ] **Time-limited data:** Prove expiry and cleanup of temporary addresses and order snapshots within 24 hours, including when no new messages arrive.
- [ ] **Hosted qualification:** Verify actual scheduler, authorization and isolation without touching pilot data until approved. Confirm required deletion and hosting approvals.
- [ ] **Invite decision:** Agree consent, support and operational readiness; obtain approval before inviting others.

## Open for grilling

Decide onboarding, retention, consent, deletion verification, incident handling and evidence. Never test against the pilot database.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
