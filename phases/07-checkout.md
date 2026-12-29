# Phase 7: Checkout

**Done (2026-12-25, dry-run only):** Non-order checkout review and 3-lock gate verified (`STATUS.md`). Live ordering stays turned off (`LIVE_CHECKOUT_ENABLED=false`).

## Ordered checklist

- [x] **Verify feasibility:** Identified Swiggy bill, order, and payment schemas via temporary read-only probe (`POST /internal/checkout-probe`, later deleted `404`). No live order.
- [x] **Verify complete bill:** Locally calculate and validate the all-in total from verified provider data in `app/checkout_rules.py`. Missing or inconsistent totals block ordering.
- [x] **Enforce budget:** Enforced default `₹1,000` spending limit (fail-closed env parsing, boundary tests in `tests/test_checkout_rules.py`).
- [x] **Bind review:** Created **checkout review** bound to the exact SHA-256 **cart check code**, address, and total; changes invalidate it.
- [x] **Require physical tap:** Accepted only the current valid Telegram button tap (plus `Cancel` button added 2026-12-25), rejecting stale, duplicate, text, or wrong-sender taps.
- [x] **Handle uncertainty:** Added non-PII `grocer_checkout_attempts` lock table (`migrations/003_checkout_attempts.sql`, applied to Neon) blocking repeat money writes on **unconfirmed order**.
- [x] **Online qualification:** Non-order dry-run path verified (36-case live Groq eval `35/36`, `write_leaks=0`; Karan confirmed dry-run `"place my order"` → tap in `@Grocerr_bot`). `LIVE_CHECKOUT_ENABLED=false` stays enforced until Karan separately approves the first real order.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
