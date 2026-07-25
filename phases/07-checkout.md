# Phase 7: Checkout

**Draft: grill and approve this phase before building.** Depends on cart, bill, privacy and confirmed provider capabilities. Live checkout stays disabled during the build.

## Ordered checklist

- [ ] **Verify feasibility:** Identify actual Swiggy bill, order and payment behavior; identify missing information and uncertain outcomes. No live order.
- [ ] **Verify complete bill:** Locally calculate the all-in total from verified provider data, including fees. Missing or inconsistent totals block ordering.
- [ ] **Enforce budget:** Locally prove the default INR 1,000 all-in cap, including boundary values; do not infer approval for a higher limit.
- [ ] **Bind review:** Create a review tied to the exact cart fingerprint, address and total. Local proof: relevant changes invalidate it.
- [ ] **Require physical tap:** Accept only the current valid Telegram button tap, not text; reject stale, duplicate or wrong-sender taps. Test without a real order.
- [ ] **Handle uncertainty:** Block repeat money writes when payment or order outcome is uncertain; prove reconciliation and recovery with isolated tests.
- [ ] **Online qualification:** With explicit hosting and messaging approvals, prove non-order paths; Karan separately authorizes and places the first real order only after qualification.

## Open for grilling

Confirm provider support, review expiry, payment recovery, budget overrides and release gates. Never enable live checkout during the build.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
