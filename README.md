<p align="center">
  <img src="app/site/logo.svg" alt="Grocer logo" width="80" height="80">
</p>

<h1 align="center">Grocer</h1>

<p align="center"><b>Swiggy Instamart on Telegram. Everyday grocery shopping by text.</b></p>

<p align="center">
  <a href="https://grocerr.vercel.app"><img src="https://img.shields.io/badge/Website-grocerr.vercel.app-000?style=flat-square" alt="Website"></a>
  <a href="https://t.me/Grocerr_bot"><img src="https://img.shields.io/badge/Telegram-@Grocerr__bot-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram Bot"></a>
  <img src="https://img.shields.io/badge/Live%20ordering-turned%20off-orange?style=flat-square" alt="Live ordering turned off">
  <img src="https://img.shields.io/badge/Tests-345%20passed-brightgreen?style=flat-square" alt="Tests">
</p>

## How it works

1. Sign in with Swiggy on the website.
2. Open `@Grocerr_bot` on Telegram and tap confirm to link your account.
3. Shop by text. All products, prices, carts, and orders come straight from Swiggy.

## Architecture

```mermaid
flowchart LR
  U["Telegram (@Grocerr_bot)"] <--> R["Render · FastAPI"]
  W["Vercel · Website"] --> R
  R --> G["Groq AI"]
  R <--> S["Swiggy Instamart"]
  R <--> D["Neon PostgreSQL"]
```

## What works

- **Find products.** Search in English or Hinglish, typos included (*"doodh kitne ka hai"*, *"amul taza 500ml"*). Tap buttons to add 1, see more options, or open your cart.
- **View cart and bill.** Ask *"show my cart"* to see your items and full Swiggy bill. Use buttons to add 1, remove 1, delete an item, review checkout, or clear the cart.
- **Edit your cart.** Add or remove 1 to 3 items at a time (*"add milk and bread"*). Clearing the cart asks for a confirm tap. Adding 4 or more units asks for a confirm tap first.
- **Pick an address.** Ask *"show my addresses"* to see your saved addresses and choose one for this session.
- **Orders and tracking.** Ask *"show my orders"* or *"track my order"* to see your latest 1 to 3 orders and delivery status.
- **Reorder.** Ask *"reorder my last order"* to check stock and current prices for up to 3 items. Nothing is added until you tap confirm.
- **Checkout review.** See the full bill, check the ₹1,000 spending limit, and see confirm and cancel buttons. Real ordering stays turned off.
- **Support and disconnect.** For refunds or cancellations, Grocer sends you to the Swiggy app. Send `/disconnect` and tap confirm to disconnect your account.

## Speed and test results

Measured on `2026-12-30` (local benchmark uses synthetic Swiggy/Groq fakes; live rows hit real endpoints):

| Live check | Result | First hit | Warm median | Notes |
| --- | --- | --- | --- | --- |
| Website home (`GET /` on Vercel) | `HTTP 200` | `315.3 ms` | `180.4 ms` | `26.7 KB` |
| OAuth redirect (`GET /?state=...` on Vercel) | `HTTP 307` | `206.3 ms` | `169.7 ms` | Redirects to Render `/oauth/callback` |
| Privacy & terms pages (Vercel) | `HTTP 200` | `400.9–429.8 ms` | `161.1–270.7 ms` | Static HTML |
| Swiggy OAuth metadata (public) | `HTTP 200` | `452.7 ms` | `278.5 ms` | Token exchange `497.9 ms`; live `@Grocerr_bot` read-only commands confirmed working (seconds not timed) |
| Live Groq check (36 cases, 12s paced) | `36/36 (100.0%)` | — | — | `write_leaks=0`, `provider_errors=0`, `privacy_ok=True` |
| Live Groq speed check (20 messages, 2026-12-25) | `19/20` | — | `654 ms` | Shortcut `0 ms` |

| Local benchmark (`scripts/bench_local.py`) | Median (`p50`) | `p95` | DB / msg | AI / msg | Swiggy / msg |
| --- | --- | --- | --- | --- | --- |
| Greeting | `13.0 ms` | `14.4 ms` | `0.0` | `0.0` | `0.0` |
| Show cart | `1006.6 ms` | `1009.8 ms` | `0.0` | `0.0` | `1.0` |
| Product search | `1001.0 ms` | `2015.9 ms` | `0.0` | `1.0` | `1.2` |
| Order history | `1006.5 ms` | `1019.5 ms` | `0.0` | `0.0` | `1.0` |
| Saved addresses | `1005.6 ms` | `1007.7 ms` | `0.0` | `0.0` | `1.0` |

| Suite | Result | Notes |
| --- | --- | --- |
| Local tests (`pytest` and `ruff`) | `345 passed in 29.29s` | Disposable local PostgreSQL; `ruff`: `All checks passed!` |

Note: Python probes to Render (`grocer-backend-qwk4.onrender.com`) hit a Cloudflare `429` challenge; Render dashboard logs confirm `grocer-backend` is live (free tier sleeps after 15 min idle). Authenticated Swiggy MCP latency requires a live Telegram session and is not checked here. Full historical log: [docs/test-log.md](docs/test-log.md).

## Safety

- **Real Swiggy data only.** Products, prices, bills, orders, and tracking come straight from Swiggy. The AI never writes them.
- **No blind retries.** If a cart change cannot be confirmed with Swiggy, Grocer tells you to check your cart instead of trying again.
- **Privacy.** Your Swiggy login is stored encrypted. Addresses and past orders are fetched live and never saved or sent to the AI. Phone numbers and emails are blocked before reaching the AI.

## Technical stack

Python, FastAPI, Neon PostgreSQL, Swiggy Instamart MCP, Telegram Bot API, Groq (`openai/gpt-oss-120b`), Vercel (website and sign-in redirect), and Render (backend).

## Status

All 8 phases are done for the single-user pilot with live ordering turned off. See [BUILD-TICKETS.md](BUILD-TICKETS.md).

Built by [Karan Wakhare](https://github.com/kwakhare5).
