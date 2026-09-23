# 05: Probe cleanup, evaluation update, and gated live write slices

**What to build:** Remove the temporary read-only capability probe, extend the paced live language-model evaluation script with Phase 4 cart-change cases, verify the full local suite passes, and execute live hosted verification slices one at a time only after separate operator approvals for each real Swiggy write scope.

**Blocked by:** 01: Temporary read-only cart-write capability probe, 02: Safe add one item end-to-end, 03: Safe remove one item end-to-end, 04: Clear cart with confirmation button.

**Status:** in-progress (local cleanup, eval update, and full suite passed; awaiting separate approval for deploy and each live write slice)

- [x] Temporary capability probe route and probe-only tests are completely removed (probe URL returns HTTP `404` once deployed).
- [x] Standalone Groq evaluation script keeps `>= 25s` pacing unchanged and covers synthetic `cart_add`, `cart_remove`, `cart_clear`, ambiguous/multi-item/invalid-quantity cases, and zero checkout/order/account write leaks.
- [x] Full local pytest suite (disposable PostgreSQL) and Ruff check pass cleanly.
- [ ] After separate approval (and key rotation status confirmed), deploy and verify live paced Groq eval, live **add one item**, live **remove one item**, and live **clear cart** one slice at a time with `LIVE_CHECKOUT_ENABLED=false`.
- [ ] Record dated commands and redacted synthetic vs. real proof in `STATUS.md`, and mark Phase 4 complete in `phases/04-cart-changes.md` and `BUILD-TICKETS.md` only when verified.
