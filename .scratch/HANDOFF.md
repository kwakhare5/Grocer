# Handoff — Grocer (Ready for Phase 4)

## Current state (2026-12-23)
- Branch: `main` (pushed to `origin/main`).
- **Phase 1 is LIVE and verified end-to-end:**
  - Website (Vercel): `https://grocerr.vercel.app/` (`HTTP 200 OK`). `?state=` redirects `307` to Render `/oauth/callback` (`vercel.json`).
  - Backend (Render): `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, `live`, `dep-dclsg88u01pc73f0aof0`, commit `579c45a`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`).
  - Swiggy OAuth: `GROCER_CLIENT_ID=swiggy-mcp`, whitelisted callback `https://grocerr.vercel.app/`.
  - Neon (`Grocer`, `plain-hall-05940457`): `grocer_confirmed_connections` (`1` row — live encrypted connection) and `grocer_telegram_inbox`.
  - Telegram: `@Grocerr_bot` webhook configured to `https://grocer-backend-qwk4.onrender.com/telegram/webhook` with secret header.
- **Phase 2 (Natural conversation) is LIVE and verified end-to-end:**
  - `app/conversation.py` (Groq `openai/gpt-oss-120b`, stdlib HTTP, zero new deps, `reasoning_effort: "low"`, `reasoning_format: "hidden"`, strict `json_schema`, privacy pre-check).
  - Earlier live Groq holdout: `14/14 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`.
- **Phase 3 (Cart and bill) is LIVE and verified end-to-end:**
  - `app/instamart_client.py`: `1.0`s serial spacing (replaced blind 25s wait), single-token in-memory MCP session reuse (cleared on token change or `401`/`403`/`-32001`), read-only `get_cart` allowlisted, HTTP `429` (`Retry-After`) and JSON-RPC `-32000` raise `SwiggyRateLimitError` without retrying or sleeping. `scripts/eval_groq.py` retains `PACING_SECONDS = 25`.
  - Real Swiggy `get_cart` contract verified via temporary probe (then removed — `POST /internal/cart-probe` returns `HTTP 404`):
    - No `addressId` required (`input_schema: {}`, `required: []`) — single Swiggy call.
    - Direct `structuredContent` (no `success`/`data` wrapper): `items`, `billBreakdown` (`lineItems` + `toPay`), `cartTotalAmount` (`str`).
    - Personal fields (`selectedAddress`, `selectedAddressDetails`) ignored and never printed/stored.
  - `app/instamart_results.py`: `format_cart()` shows verified items and bill lines only; flags missing/null/negative/`NaN` bill lines or absent bill sections without guessing `₹0` or fake sums; distinct empty cart (`"Your Swiggy cart is empty."`).
  - `app/conversation.py` & `app/shopping.py`: `cart_lookup` intent wired to `Shopping.cart()` with distinct replies for populated, empty, expired, rate-limited, and failed reads.
  - Full local pytest suite after probe removal: `185 passed in 14.76s` (disposable local PostgreSQL `grocer-synthetic-hosted-runtime`, `127.0.0.1:51828`); Ruff `All checks passed!`.
  - Live `@Grocerr_bot` proof: `"show my cart"` returned verified item, pack/quantity, line price, `Item Total`, `Handling Fee`, `Delivery Partner Fee: FREE`, and `To Pay` with zero personal address fields shown.
  - Spec & tickets: `.scratch/cart-and-bill/`.

## Open follow-ups (not claimed done)
- Run updated paced live `scripts/eval_groq.py` (includes `cart_lookup` / `"mera cart dikhao"` / `"track my order"`; needs `GROQ_API_KEY` in shell).
- **Security follow-up:** Rotate `GROCER_WEBHOOK_SECRET`, `GROQ_API_KEY`, **Render API key**, and `GROCER_TELEGRAM_TOKEN` (previously visible in chat/terminal output).
- Pending Phase 1 live checks: live `/disconnect`, live token refresh / 401 recovery.
- Later core conversation-loop upgrades logged in git history: short-term RAM memory, bounded multi-item read-only tool loop, RAM address cache, natural grounded replies.

## Decisions locked in
- Single-user pilot only.
- Groq (`openai/gpt-oss-120b`) only.
- Keep `LIVE_CHECKOUT_ENABLED=false`.
- Render deploys via `render deploys create srv-dagm3fijnfac73e5iod0 --commit <SHA> --wait --confirm` (auto-deploy did not trigger automatically after push).

## Next step in new chat
- Start **Phase 4: Cart changes** (`phases/04-cart-changes.md`) with `/grill-with-docs`.
- Note: real Swiggy cart writes require explicit approval for the first real account write. Keep checkout locked off (`LIVE_CHECKOUT_ENABLED=false`).
