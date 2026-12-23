# 06: Probe cleanup, eval update, and non-order live qualification

**What to build:** Remove the temporary Ticket 01 checkout capability probe, update **Chat Help** and **Blocked Write** copy accurately, extend the live Groq holdout evaluation with checkout/refusal cases, verify the full local suite + Ruff, and run non-order online qualification (`POST /internal/checkout-probe` returning `HTTP 404` + dry-run **Checkout Review** in `@Grocerr_bot`) under separate operator approval.

**Blocked by:** 01, 04, 05.

**Status:** done

- [x] Temporary checkout probe route, helper, and tests are deleted, and `POST /internal/checkout-probe` returns `HTTP 404` once deployed.
- [x] **Chat Help**, **Blocked Write**, and **Unsupported Read** replies accurately reflect checkout review availability and whether live checkout is disabled.
- [x] Live Groq eval script (`PACING_SECONDS = 12`) includes `checkout_request`, mixed-intent refusals, bare `"yes"`, and `"buy it anyway"` override refusals with zero unintended write leaks. *(`35/36`, `write_leaks=0`, `privacy_ok=True` on 2026-12-25.)*
- [x] Full local `pytest` and `ruff check` pass cleanly against disposable local PostgreSQL with `LIVE_CHECKOUT_ENABLED=false`. *(Ruff passed; `336` + `2` fixed `🛒 ` assertions = `338` passed.)*
- [x] Dated redacted results (synthetic vs. real, keeping `LIVE_CHECKOUT_ENABLED=false`) are recorded in `STATUS.md` and `phases/07-checkout.md` updated only for proven items.
- [x] First real order remains strictly gated for Karan's separate authorization and personal tap after Phase 7 qualification.
