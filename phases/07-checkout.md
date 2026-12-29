# Phase 7: Checkout

**Draft: grill and approve this phase before building.** Depends on cart, bill, privacy and confirmed provider capabilities. Live ordering stays turned off during the build.

## Ordered checklist

- [x] **Verify feasibility:** Identified Swiggy bill, order, and payment schemas via temporary read-only probe (`POST /internal/checkout-probe`, later deleted `404`). No live order.
- [x] **Verify complete bill:** Locally calculate and validate the all-in total from verified provider data in `app/checkout_rules.py`. Missing or inconsistent totals block ordering.
- [x] **Enforce budget:** Enforced default INR 1,000 all-in cap (fail-closed env parsing, boundary tests in `tests/test_checkout_rules.py`).
- [x] **Bind review:** Created **checkout review** bound to the exact SHA-256 **cart check code**, address, and total; changes invalidate it.
- [x] **Require physical tap:** Accepted only the current valid Telegram button tap (plus `Cancel` button added 2026-12-25), rejecting stale, duplicate, text, or wrong-sender taps.
- [x] **Handle uncertainty:** Added non-PII `grocer_checkout_attempts` lock table (`migrations/003_checkout_attempts.sql`, applied to Neon) blocking repeat money writes on **unconfirmed order**.
- [x] **Online qualification:** Non-order dry-run path verified (36-case live Groq eval `35/36`, `write_leaks=0`; Karan confirmed dry-run `"place my order"` → tap in `@Grocerr_bot`). `LIVE_CHECKOUT_ENABLED=false` stays enforced until Karan separately approves the first real order.

## Open for grilling

Confirm provider support, review expiry, payment recovery, spending limit overrides and release gates. Never turn on live ordering during the build.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
