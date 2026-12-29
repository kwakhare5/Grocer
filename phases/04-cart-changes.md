# Phase 4: Cart changes

**Done (2026-12-23):** Local synthetic suite (`218 passed`), Ruff, live Swiggy schema probe (removed, `HTTP 404`), paced live Groq eval (`25/25`, `write_leaks=0`), and Render deploy (`b129225`) are recorded in `STATUS.md`. Live ordering stays turned off (`LIVE_CHECKOUT_ENABLED=false`).

## Ordered checklist

- [x] **Verify write capabilities:** Verified live `update_cart`, `clear_cart`, and `search_products` redacted schemas via temporary read-only probe (then removed; `POST /internal/cart-write-probe` returns `HTTP 404`).
- [x] **Resolve one item:** Ground clear requests in real in-stock products (`similarProducts` ignored); ambiguity (`ca_` buttons, up to 3), unavailable items, invalid quantities, and `maxQuantity` never cause writes.
- [x] **Add one item:** Explicit add with read-before/after `get_cart`, preserving existing items, untruncated bill reply, and **unconfirmed change** safety with zero blind retries.
- [x] **Remove one item:** Cart-first single-item removal (`cr_` buttons when ambiguous), preserving remaining items, `items: []` on last item, and **unconfirmed change** safety.
- [x] **Clear cart:** Mandatory fresh one-use `cc_` confirmation button (text `"yes"` never clears), re-read verification, and **unconfirmed change** safety.
- [x] **Online slices:** Deployed to Render (`f83a67b`, cleanup `b129225`), live Groq eval `25/25 (100.0%)`, and Karan reported completing Telegram add/remove/clear checks (verbatim bot replies not pasted in chat).

## Open for grilling

Agree product selection, quantity, confirmation, concurrency, duplicate events, uncertain writes and bill presentation. No checkout.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
