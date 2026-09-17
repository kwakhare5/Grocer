# 03: Production Groq wiring and fail-closed startup

**What to build:** Require `GROQ_API_KEY` when hosted mode is enabled and wire the real Groq interpreter into the production app composition so production never silently falls back to raw-text product search. Keep `LIVE_CHECKOUT_ENABLED=false` and preserve all existing hosted safety prerequisites.

**Blocked by:** 02: Route Telegram messages through interpretation

**Status:** done

- [x] Hosted startup fails closed with `ValueError` when `GROCER_HOSTED_ENABLED=1` and `GROQ_API_KEY` is missing, empty, or whitespace-only.
- [x] Disabled mode (`GROCER_HOSTED_ENABLED` unset/not `1`) still starts safely without requiring `GROQ_API_KEY`.
- [x] Production webhook routes normal chat messages through the wired interpreter and never falls back to raw-text Swiggy search.
- [x] `LIVE_CHECKOUT_ENABLED=false` and existing single-process/callback/logging checks remain strictly enforced.
- [x] Full synthetic pytest suite (against disposable local PostgreSQL) and `python -m ruff check app tests` pass.
