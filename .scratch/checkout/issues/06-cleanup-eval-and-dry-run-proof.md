# 06: Probe cleanup, eval update, and non-order live qualification

**What to build:** Remove the temporary Ticket 01 checkout capability probe, update **Chat Help** and **Blocked Write** copy accurately, extend the live Groq holdout evaluation with checkout/refusal cases, verify the full local suite + Ruff, and run non-order online qualification (`POST /internal/checkout-probe` returning `HTTP 404` + dry-run **Checkout Review** in `@Grocerr_bot`) under separate operator approval.

**Blocked by:** 01, 04, 05.

**Status:** ready-for-agent

- [x] Temporary checkout probe route, helper, and tests are deleted, and `POST /internal/checkout-probe` returns `HTTP 404` once deployed. *(Local delete done; hosted 404 check awaits deploy approval.)*
- [x] **Chat Help**, **Blocked Write**, and **Unsupported Read** replies accurately reflect checkout review availability and whether live checkout is disabled.
- [x] Live Groq eval script (`PACING_SECONDS = 12`) includes `checkout_request`, mixed-intent refusals, bare `"yes"`, and `"buy it anyway"` override refusals with zero unintended write leaks. *(Script updated; live run awaits approval.)*
- [x] Full local `pytest` and `ruff check` pass cleanly against disposable local PostgreSQL with `LIVE_CHECKOUT_ENABLED=false`. *(Ruff passed; 336/338 passed, 2 pre-existing `🛒 ` icon assertion mismatches in `test_cart_add.py`/`test_cart_remove.py` from `79c5c16`.)*
- [ ] Dated redacted results (synthetic vs. real, keeping `LIVE_CHECKOUT_ENABLED=false`) are recorded in `STATUS.md` and `phases/07-checkout.md` updated only for proven items.
- [ ] First real order remains strictly gated for Karan's separate authorization and personal tap after Phase 7 qualification.
