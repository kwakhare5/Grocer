# Handoff — Grocer (All 8 Phases + UX + Copy Cleanup Complete, Safe Mode)

## Current state (2026-12-29)
- Branch: `main` (pushed to `origin/main` at `3901ece`).
- **Website (Vercel):** `https://grocerr.vercel.app/` (auto-deploys from `main`; landing, privacy, terms, and 404 pages aligned with real bot copy).
- **Backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`). Commit `3901ece` deployed (`dep-dcplp3sipgvc73b7l2kg`).
- **Neon (`Grocer`, `plain-hall-05940457`):** `grocer_confirmed_connections`, `grocer_telegram_inbox`, `grocer_checkout_attempts` (legacy `pending_credentials` untouched).
- **Telegram:** `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook`.
- **Verification:** Copy/name scan returned `0` hits across live files; Ruff passed; `107` targeted non-DB tests passed on `3901ece` (`345` full suite with disposable local PG last run on `2026-12-25`). Latest live Groq 36-case eval (`2026-12-25`, `eddb660`): `35/36 (97.2%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`.
- **Docs:** `AGENTS.md`, `README.md` (Mermaid diagram), `GLOSSARY.md`, `SPEC.md`, `BUILD-TICKETS.md`, `phases/01–08`, `docs/data-inventory.md`, `docs/runbook.md`, and `docs/test-log.md` are synced.

## Open items (future, only when requested)
- Observe real Swiggy past-order and delivery-tracking shapes once a real Swiggy order exists (`get_orders` returned `0` orders in probe).
- Re-run live Groq eval if prompts change (prompt tightened for pack-size quantity rule on `2026-12-25`).
- `LIVE_CHECKOUT_ENABLED=false` stays locked until Karan explicitly approves testing the first real order.
