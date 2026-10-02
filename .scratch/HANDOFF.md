# Handoff — Grocer (Ready for Phase 5)

## Current state (2026-12-24)
- Branch: `main` (pushed to `origin/main`).
- **Website (Vercel):** `https://grocerr.vercel.app/` (`560dd7c`, `READY`, Airy Sky `#f8fafd`/`#162436`/`#007ae5`, `Lora` + `Inter`, single-color `logo.svg`, iPhone bezel chat mockup, plain everyday copy; `?state=` OAuth redirect intact in `vercel.json`).
- **Backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `live`, `dep-dclvu76gekts739p9efg`, commit `b129225`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`).
- **Swiggy OAuth:** `GROCER_CLIENT_ID=swiggy-mcp`, whitelisted callback `https://grocerr.vercel.app/`.
- **Neon (`Grocer`, `plain-hall-05940457`):** `grocer_confirmed_connections` and `grocer_telegram_inbox`.
- **Telegram:** `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook`.
- **Phase 4 (Cart changes) is DONE:**
  - Verified live `update_cart`, `clear_cart`, and `search_products` schemas via temporary read-only probe (then removed — both `/internal/cart-probe` and `/internal/cart-write-probe` return `HTTP 404`).
  - `app/instamart_client.py`: separate `call_cart_write()` (`update_cart`, `clear_cart` only; read-only helpers still reject writes; zero auto-retries).
  - `app/shopping.py`: `add()`, `remove()`, `request_clear()` with `ca_`/`cr_`/`cc_` buttons, shared `_dispatch_and_reread()` **Uncertain Write** safety, and `cart_item_arg()` helper.
  - `tests/cart_fakes.py`: shared fake HTTP/Telegram test helpers.
  - Full local suite: `218 passed in 20.42s` (disposable PostgreSQL `127.0.0.1:51828`); Ruff `All checks passed!`.
  - Paced live Groq eval (`scripts/eval_groq.py`, key stored in git-ignored `.env.local`): `25/25 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`.
  - Spec & tickets: `.scratch/cart-changes/`.

## Open follow-ups (not claimed done)
- **Security follow-up:** Rotate `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, and `GROCER_TELEGRAM_TOKEN` (previously shared in chat/terminal).
- Pending Phase 1 live checks: live `/disconnect`, live token refresh / 401 recovery.
- Telegram live cart-change replies: Karan reported `"done"` (verbatim bot replies and last-item `items: []` response were not pasted in chat).

## Next step
- Start **Phase 5: More shopping** (`phases/05-more-shopping.md`) with `/grill-with-docs`.
- Keep `LIVE_CHECKOUT_ENABLED=false`.
