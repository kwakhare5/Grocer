<p align="center">
  <img src="app/site/logo.svg" alt="Grocer logo" width="80" height="80">
</p>

<h1 align="center">Grocer</h1>

<p align="center"><b>Swiggy Instamart on Telegram. Everyday grocery shopping by text.</b></p>

<p align="center">
  <a href="https://grocerr.vercel.app"><img src="https://img.shields.io/badge/Website-grocerr.vercel.app-000?style=flat-square" alt="Website"></a>
  <a href="https://t.me/Grocerr_bot"><img src="https://img.shields.io/badge/Telegram-@Grocerr__bot-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram Bot"></a>
  <img src="https://img.shields.io/badge/Live%20checkout-locked-orange?style=flat-square" alt="Live checkout locked">
  <img src="https://img.shields.io/badge/Tests-345%20passed-brightgreen?style=flat-square" alt="Tests">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Swiggy%20MCP-FC8019?style=flat-square&logo=swiggy&logoColor=white" alt="Swiggy MCP">
  <img src="https://img.shields.io/badge/Telegram-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram">
  <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/Groq-F55036?style=flat-square" alt="Groq">
  <img src="https://img.shields.io/badge/Vercel-000000?style=flat-square&logo=vercel&logoColor=white" alt="Vercel">
  <img src="https://img.shields.io/badge/Render-46E3B7?style=flat-square&logo=render&logoColor=black" alt="Render">
</p>

## How it works

1. Sign in with Swiggy from the website (OAuth callback handled via Vercel).
2. Confirm the link by tapping the button in `@Grocerr_bot`.
3. Shop by text — Swiggy stays the source of truth for every product, price, cart, and order.

## Architecture

<p align="center">
  <img src="docs/flow.svg" alt="Grocer architecture flow" width="100%">
</p>

## What works

- **Product lookup:** English, Hinglish, and typo-tolerant search (*"doodh kitne ka hai"*, *"amul taza 500ml"*) with `Add 1`, `More options`, and `Cart` buttons.
- **Cart & bill:** View current items and verified Swiggy bill (*"show my cart"*) with `−1`/`+1`/`Remove` (1–3 items), `Review checkout`, and `Clear cart` buttons.
- **Cart edits:** Add or remove 1–3 items at a time (*"add milk and bread"*), clear with confirm/`Cancel`, and confirm before adding ≥ 4 units.
- **Addresses:** List saved addresses (full numbered list + short buttons) and pick an in-memory Active Address (*"show my addresses"*).
- **Orders & tracking:** Read-only latest 1–3 past orders and delivery status (*"show my orders"*, *"track my order"*).
- **Reorder preview:** Check up to 3 items from your last order with zero auto-write; confirm with a button tap (*"reorder my last order"*).
- **Checkout review (dry-run):** Full verified bill, **Budget Cap** check, and confirm/`Cancel` buttons — live ordering remains locked (`LIVE_CHECKOUT_ENABLED=false`).
- **Support & disconnect:** Honest handoff to the Swiggy app for refunds/cancellations; `/disconnect` with confirm/`Cancel`.

## Performance

| Flow | `p50` | DB/req | Groq/req | Swiggy/req |
| --- | --- | --- | --- | --- |
| Greeting | `58.6 → 15.1 ms` | `3 → 0` | `1 → 0` | `0` |
| Show cart | `1015.3 → 992.8 ms` | `7 → 0` | `1 → 0` | `1` |
| Product search | `2030.0 → 1006.6 ms` | `11 → 0` | `1` | `2.0 → 1.2` |
| Order history | `1002.9 → 1005.3 ms` | `7 → 0` | `1 → 0` | `1` |
| Saved addresses | `1012.2 → 1005.3 ms` | `7 → 0` | `1 → 0` | `1` |

| Check | Score | Write leaks | Errors | Notes |
| --- | --- | --- | --- | --- |
| Full local suite (`pytest` + `ruff`) | `345 passed` | — | `0` | Ruff clean; disposable local PG |
| Live Groq eval (36-case) | `35/36 (97.2%)` | `0` | `0` | `privacy_ok=True` |
| Live Groq eval (20-msg latency) | `19/20` | `0` | `0` | Shortcut `0 ms` · Groq `654 ms` `p50` |

Full run-by-run log: [docs/test-log.md](docs/test-log.md).

## Safety

- **No invented data:** Products, prices, bills, orders, and tracking come strictly from Swiggy — never written by the LLM (`openai/gpt-oss-120b` on Groq).
- **No blind retries:** Unconfirmed cart updates are reported as uncertain and never retried automatically.
- **Privacy:** Credentials stay encrypted in Neon PostgreSQL; addresses and order history are fetched live and never stored or sent to Groq. Phone numbers and emails are blocked before reaching the LLM.

## Roadmap

All 8 phases are complete for the single-user pilot in safe mode (`LIVE_CHECKOUT_ENABLED=false`), tracked in [BUILD-TICKETS.md](BUILD-TICKETS.md).

Built by [Karan Wakhare](https://github.com/kwakhare5).
