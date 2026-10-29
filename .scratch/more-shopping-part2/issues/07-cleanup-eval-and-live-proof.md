# 07: Cleanup, paced Groq eval, and live Phase 5 Part 2 proof

**What to build:** Delete the temporary `POST /internal/part2-probe` endpoint, update **Chat Help**, **Unsupported Read**, and **Blocked Write** replies (plus **Unsupported Read** in `GLOSSARY.md`) for full Phase 5 capabilities, extend `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) with all Part 2 intents and address-edit refusals, run the full local suite and Ruff, and (only after separate operator approvals) deploy, confirm probe `HTTP 404`, run the paced live Groq eval, record dated redacted proof in `STATUS.md`, and mark Phase 5 done in `BUILD-TICKETS.md`.

**Blocked by:** 01: Temporary read-only Part 2 reply-shape probe, 02: Saved addresses & in-memory Active Address, 03: Read-only order history (latest 1–3 orders), 04: Read-only delivery tracking, 05: Two-step Reorder Preview and button-confirmed cart add, 06: Honest Support handoff.

**Status:** in-progress (local cleanup & 262 tests green; deploy, probe 404, and live eval pending approval)

- [x] Temporary `POST /internal/part2-probe` route, module, and tests are completely deleted.
- [x] **Chat Help**, **Unsupported Read**, **Blocked Write**, and `GLOSSARY.md` accurately reflect supported Phase 5 flows and remaining disabled/unsupported items.
- [x] `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) covers `address_list`, `order_history`, `order_track`, `reorder_preview`, `support_handoff`, and address-edit/checkout refusals (`0` write leaks).
- [x] Full local test suite (`python -m pytest -q`) and Ruff (`python -m ruff check app tests scripts/eval_groq.py`) pass against disposable PostgreSQL. (`262` green; Ruff `All checks passed!`.)
- [ ] With separate operator approval: deployed to Render (`LIVE_CHECKOUT_ENABLED=false`), `POST /internal/part2-probe` returns `HTTP 404`, paced live Groq eval passes, and approved live Telegram checks are verified.
- [ ] Dated redacted proof is recorded in `STATUS.md` and Phase 5 is marked `[x]` in `BUILD-TICKETS.md`.
