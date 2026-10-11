# 04: Cleanup, paced Groq eval, and live Phase 5 Part 1 proof

**What to build:** Remove the temporary read-only capability probe, update **Chat Help**, **Unsupported Read**, and **Blocked Write** copy for multi-item cart changes (1–3 items), extend the paced Groq holdout evaluation script with multi-item/split/mixed-intent cases, run full local checks, and (only after separate operator approvals) deploy, verify probe removal (`HTTP 404`), run the paced live Groq eval, verify any approved live multi-item write, record dated redacted results in `STATUS.md`, and propose Phase 5 Part 2 tickets from Ticket 01's verified tool list.

**Blocked by:** 01: Temporary read-only Phase 5 capability probe, 02: Multi-item cart add (up to 3 items), 03: Multi-item cart remove (up to 3 items).

**Status:** in-progress (local cleanup and checks done; deploy, probe 404, and live eval pending approval)

- [x] Temporary `POST /internal/phase5-probe` route, module, and tests are completely deleted.
- [x] **Chat Help**, **Unsupported Read**, and **Blocked Write** replies accurately state what Grocer supports (product lookup, cart/bill check, add/remove 1–3 items, clear cart with button tap) and what remains pending/disabled.
- [x] `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) covers multi-item `cart_add`, multi-item `cart_remove`, 4+ item split **Clarification**, and mixed-intent refusals (`add milk and remove bread`, `add milk and checkout`), verifying `0` write leaks.
- [x] Full local test suite (`python -m pytest -q`) and Ruff (`python -m ruff check app tests scripts/eval_groq.py`) pass against disposable PostgreSQL. (`241 passed in 25.36s`; Ruff `All checks passed!`.)
- [ ] With separate operator approval: deployed to Render (`LIVE_CHECKOUT_ENABLED=false`), `POST /internal/phase5-probe` returns `HTTP 404`, paced live Groq eval passes, and any approved live multi-item Telegram check is verified.
- [ ] Dated redacted synthetic vs. real evidence is recorded in `STATUS.md` (with no secrets or personal data), and Phase 5 Part 2 order is ready based on Ticket 01's recorded tool list.
