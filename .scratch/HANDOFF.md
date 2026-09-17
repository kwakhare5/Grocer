# Handoff — Grocer (Ready for Phase 3)

## Current state (2026-12-23)
- Branch: `main` at `6bdfbe4` (pushed to `origin/main`).
- **Phase 1 is LIVE and verified end-to-end:**
  - Website (Vercel): `https://grocerr.vercel.app/` (`HTTP 200 OK`). `?state=` redirects `307` to Render `/oauth/callback` (`vercel.json`). Button points to `https://grocer-backend-qwk4.onrender.com/connect/start`.
  - Backend (Render): `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `live`, `dep-dclr0uks728c73fv51ug`, commit `6bdfbe4`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`).
  - Render env vars cleaned to `18` active keys: all `GROCER_*`, `GROQ_API_KEY`, `LIVE_CHECKOUT_ENABLED`, `PYTHON_VERSION`, `WEB_CONCURRENCY`.
  - Swiggy OAuth: `GROCER_CLIENT_ID=swiggy-mcp`, whitelisted callback `https://grocerr.vercel.app/`.
  - Neon (`Grocer`, `plain-hall-05940457`): `grocer_confirmed_connections` (`1` row — live encrypted connection) and `grocer_telegram_inbox`.
  - Telegram: `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook` with secret header.
- **Phase 2 (Natural conversation) is LIVE and verified end-to-end:**
  - Added `app/conversation.py` (Groq `openai/gpt-oss-120b`, stdlib HTTP, zero new deps, `reasoning_effort: "low"`, `reasoning_format: "hidden"`, strict `json_schema`, custom `User-Agent`, phone/email privacy pre-check, 5 validated intents).
  - Wired into `app/shopping.py`, `app/telegram_webhook.py`, and `app/production.py` (`GROQ_API_KEY` required fail-closed when hosted mode is enabled).
  - Synthetic full suite against `grocer-synthetic-hosted-runtime` (`127.0.0.1:51828`): `python -m pytest -q` -> `160 passed in 13.43s`; `python -m ruff check app tests` -> `All checks passed!`.
  - Live Groq holdout (`scripts/eval_groq.py`, paced 25s apart): `14/14 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`.
  - Karan confirmed everyday messages work live in `@Grocerr_bot`.
  - Domain glossary created at `GLOSSARY.md`; spec/tickets in `.scratch/natural-conversation/`.
  - **Note:** `STATUS.md` and `.scratch/natural-conversation/issues/04-live-groq-evaluation-and-online-slice.md` have the live Phase 2 confirmation updated locally (not yet committed).

## Logged upgrades for later (core conversation loop — do NOT patch example-by-example)
Real live example caught Phase 2's intentional training-wheel limits (`"i want bourbon biscuit and 2 milk"` → asked which one → replied `"milk"` → bot forgot `bourbon biscuit` and ignored quantity `2`):
1. **Short-term in-memory conversation memory** (last few turns in RAM only, cleared on `/disconnect` and restart; never persisted to DB; never includes addresses, credentials, or order history).
2. **Bounded read-only tool-calling loop** (let Groq search multiple items and read verified Swiggy packs/prices/availability, including requested quantities, while Python enforces read vs basket vs checkout locks).
3. **Session address cache** (remember chosen delivery address in RAM with short TTL so repeat turns skip `get_addresses` and avoid the extra 25s Swiggy wait).
4. **Natural grounded replies** written from verified Swiggy tool results (Python keeps prices/products grounded and prevents hallucination).

## Decisions locked in
- **Single-user pilot only** (multi-user and invitations skipped).
- **AI approach:** Groq (`openai/gpt-oss-120b`) only — no hardcoded keywords or rigid commands.
- **Keep checkout locked off:** `LIVE_CHECKOUT_ENABLED=false`.
- **Pending Phase 1 live checks:** live `/disconnect`, live token refresh / 401 recovery.
- **Security follow-up:** Rotate the **Groq API key**, **Render API key**, and **Telegram token** previously shared in chat (and update `GROQ_API_KEY` / `GROCER_TELEGRAM_TOKEN` on Render after rotating).

## Next step in new chat
- Start **Phase 3: Cart and bill** (`phases/03-cart-and-bill.md`) with `/grill-with-docs`.
- Read-only only in Phase 3: verify Swiggy cart read interface and bill fields, display empty/populated cart, show only verified amounts and explicitly mark missing totals, handle refresh/expiry. No cart changes or checkout yet.
- Free-tier evaluations stay paced at least 25 seconds apart; use synthetic inputs first.
