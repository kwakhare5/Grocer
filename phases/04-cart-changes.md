# Phase 4: Cart changes

**Draft: grill and approve this phase before building.** Depends on read-only cart and bill.

## Ordered checklist

- [ ] **Verify write capabilities:** Identify actual Swiggy product identifiers, quantities and write/error behavior. Agree real-write approval and scope before any account mutation.
- [ ] **Resolve one item:** Ground a clear request in a real available product and quantity. Local proof: ambiguity, unavailable products and question-only requests never cause writes.
- [ ] **Add one item:** Implement one explicit add and re-read the cart. Local proof: result displays verified updated cart; failure or uncertain outcome is not reported as success or blindly retried.
- [ ] **Remove one item:** Implement one clear removal and re-read. Local proof: missing item, invalid quantity and uncertain outcome are handled honestly.
- [ ] **Clear cart:** Implement clear as its own behavior after agreeing its confirmation. Local proof: no accidental clear and updated cart is read back.
- [ ] **Online slices:** Obtain separate authorization for each real-account write scope and hosted messaging; prove add, remove and clear incrementally, recording evidence.

## Open for grilling

Agree product selection, quantity, confirmation, concurrency, duplicate events, uncertain writes and bill presentation. No checkout.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
