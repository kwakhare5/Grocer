# Handoff — Grocer (All 8 Phases + UX Complete, Safe Mode)

## Current state (2026-12-26)
- Branch: `main` (pushed to `origin/main` at `2f543f4`).
- **Website (Vercel):** `https://grocerr.vercel.app/` (auto-deploys from `main`; updated hero, iPhone demo mockup with quick buttons & numbered pickers, Safe by default section, FAQ alignment, and clean copy).
- **Backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`). Commit `2f543f4` was triggered on Render (`dep-dcnavunlk1mc73e69m00`).
- **Neon (`Grocer`, `plain-hall-05940457`):** `grocer_confirmed_connections`, `grocer_telegram_inbox`, `grocer_checkout_attempts` (legacy `pending_credentials` untouched).
- **Telegram:** `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook`.
- **Verification:** `345 passed in 29.75s` (disposable local PG) and Ruff `All checks passed!`. Latest live Groq 36-case eval (`2026-12-25`, `eddb660`): `35/36 (97.2%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`.
- **Docs:** `README.md`, `BUILD-TICKETS.md`, `STATUS.md`, `docs/test-log.md`, `docs/data-inventory.md`, and `docs/runbook.md` are synced.

## Open items (future, only when requested)
- Observe real Swiggy past-order & delivery-tracking shapes once a real Swiggy order exists (`get_orders` returned `0` orders in probe).
- Re-run live Groq eval if prompts change (prompt tightened for pack-size quantity rule on `2026-12-25`).
- `LIVE_CHECKOUT_ENABLED=false` stays locked until Karan explicitly approves testing the first real order.
