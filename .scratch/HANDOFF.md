# Handoff — Grocer (Ready for Phase 6)

## Current state (2026-12-24)
- Branch: `main` (pushed to `origin/main`).
- **Website (Vercel):** `https://grocerr.vercel.app/` (commit `b4825e0`, all 4 Connect Swiggy buttons/links point directly to Render `/connect/start`, `connect.js?v=2`, fact-strip and dead CSS removed, `?state=` OAuth redirect intact in `vercel.json`).
- **Backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `live`, `dep-dcmgde0ae00c73db1k8g`, commit `afbac5c`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`).
- **Swiggy OAuth:** `GROCER_CLIENT_ID=swiggy-mcp`, whitelisted callback `https://grocerr.vercel.app/`.
- **Neon (`Grocer`, `plain-hall-05940457`):** `grocer_confirmed_connections` and `grocer_telegram_inbox`.
- **Telegram:** `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook`.
- **Phase 5 (More shopping, Parts 1 & 2) is DONE:**
  - Discovered all 17 Swiggy MCP tools and Part 2 reply shapes via temporary read-only probes (both deleted — `/internal/phase5-probe` and `/internal/part2-probe` return `HTTP 404`).
  - Part 1: multi-item `add_many()` / `remove_many()` (1–3 items), independent per-group button timers (`ca_`/`cr_`/`cc_`), `29/29` live Groq eval.
  - Part 2: `app/more_actions.py` (`MoreActionsMixin`) — saved addresses + in-memory **Active Address** (`sa_`, survives token refreshes, clears on disconnect/reconnect/restart), read-only order history (`get_orders`), read-only delivery tracking (`get_delivery_status`, `to_`), two-step **Reorder Preview** (3-item cap, zero auto-write, `ro_`), and honest support handoff (never calls `report_error`).
  - Shared `merge_cart_add_items()` in `app/instamart_results.py` and `make_cart_client()` reused across tests.
  - Full local suite: `262 passed`; Ruff `All checks passed!`.
  - Live Groq eval pacing updated to `12s` (`AGENTS.md`, `SPEC.md`, `scripts/eval_groq.py`). Targeted re-check after prompt fix: `8/8`.
  - Specs & tickets: `.scratch/more-shopping/` and `.scratch/more-shopping-part2/`.

## Next step
- Start **Phase 6: Privacy and more users** (`phases/06-privacy-and-more-users.md`) with `/grill-with-docs`.
- Keep `LIVE_CHECKOUT_ENABLED=false`.
