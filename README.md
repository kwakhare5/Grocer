<p align="center">
  <img src="app/site/logo.svg" alt="Grocer logo" width="80" height="80">
</p>

<h1 align="center">Grocer</h1>

<p align="center"><b>Swiggy Instamart on Telegram. Everyday grocery shopping by text.</b></p>

<p align="center">
  <a href="https://grocerr.vercel.app"><img src="https://img.shields.io/badge/Website-grocerr.vercel.app-000?style=flat-square" alt="Website"></a>
  <a href="https://t.me/Grocerr_bot"><img src="https://img.shields.io/badge/Telegram-@Grocerr__bot-26A5E4?style=flat-square&logo=telegram&logoColor=white" alt="Telegram Bot"></a>
  <img src="https://img.shields.io/badge/Live%20ordering-turned%20off-orange?style=flat-square" alt="Live ordering turned off">
  <img src="https://img.shields.io/badge/Tests-457%20verified-brightgreen?style=flat-square" alt="Tests">
</p>

## How it works

1. Sign in with Swiggy on the website.
2. Open `@Grocerr_bot` on Telegram and tap confirm to link your account.
3. Shop by text. All products, prices, carts, and orders come straight from Swiggy.

## Architecture

```mermaid
flowchart TD
  U["Telegram (@Grocerr_bot)"]
  W["Vercel Website"]

  subgraph B["Render · FastAPI"]
    WH["Secret + Single-User Guard"]
    SC["Privacy Filter & Shortcuts"]
    PY["Python Rules & 3-Lock Gate"]
  end

  G["Groq AI"]
  S["Swiggy Instamart MCP"]
  D["Neon PostgreSQL"]

  W -->|"OAuth redirect"| B
  U <-->|"chat & taps"| WH
  WH --> SC
  SC -->|"shortcuts"| PY
  SC -->|"no PII"| G
  G -->|"intent JSON"| PY
  PY <-->|"never called by AI"| S
  PY <-->|"encrypted login & locks"| D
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

All live rows below were measured directly on `2026-12-31` from non-PII Render timing logs (`LIVE_CHECKOUT_ENABLED=false`). Column **After (`d1c4acd` + `7a38be1`)** combines both post-rollout runs (`34/34` webhooks `ok`, `0` errors, `0` `429`s) with keep-alive HTTPS connections, parallel button ack, single-write inbox claims, and reduced DB reads:

| Real production stage (Render → providers) | Baseline `p50` (`9714471`, `n=30`) | After `p50` (`d1c4acd` + `7a38be1`, `n=34`) | Calls (`ok`) |
| --- | ---: | ---: | --- |
| **End-to-end webhook (button taps)** | `2,444.8 ms` | **`894.9 ms`** | `15/15` (`max=3,089 ms`) |
| **End-to-end webhook (messages)** | `2,316.3 ms` | **`977.9 ms`** | `19/19` (`max=3,881 ms`) |
| Telegram `sendMessage` | `901.0 ms` | **`468.1 ms`** | `33/33` (`max=1,205 ms`) |
| Telegram `answerCallbackQuery` (parallel, `3 s` cap) | `~900 ms` serial* | **`365.0 ms`** | `15/15` (`errs=[]`) |
| Neon PostgreSQL inbox (`db_in` + `db_out`) | `20.7 ms` | **`12.4 ms`** | `34/34` (`max=20.9 ms`) |
| Swiggy `get_cart` | `704.7 ms` | **`327.6 ms`** | `16/16` (`max=610.8 ms`) |
| Swiggy `get_addresses` | `323.4 ms` | **`264.0 ms`** | `3/3` (`min=128.1 ms`) |
| Swiggy `get_orders` | `487.2 ms` | **`367.6 ms`** | `1/1` |
| Swiggy `clear_cart` | `406.4 ms` | **`257.0 ms`** | `2/2` (`min=153.3 ms`) |
| Swiggy `update_cart` | `469.6 ms` | `696.0 ms` | `2/2` (small sample) |
| Swiggy `search_products` | `1,071.4 ms` | **`856.2 ms`** | `3/3` (`min=770.9 ms`) |
| Swiggy cold handshake (`initialize` / `tools/list`) | `586.6 / 669.3 ms` | **`231.6 / 329.2 ms`** | `2/2` each |
| Groq `openai/gpt-oss-120b` (live on Render) | `546.0 ms` | **`408.5 ms`** | `10/10` (`max=587.1 ms`) |

*\*Baseline had 1 `13.3 s` callback-ack wait; `0` errors in both runs.*

| Live check (`2026-12-31`) | Result | Notes |
| --- | --- | --- |
| Groq holdout eval (`scripts/eval_groq.py`, baseline + pure `144`-case suite) | `36/36 (100.0%)` baseline | `write_leaks=0`, `privacy_ok=True`; `n=32` Groq `p50=539.6 ms` (`p95=831.3 ms`). Suite upgraded to `144` non-shortcut cases (`shortcut=0`, stop-on-`429`, `--dry-run` verified); full live run awaits daily quota reset (`12/100` left) |
| Website (`https://grocerr.vercel.app`, 5 hits each) | `HTTP 200` / `307` | `/` warm `p50=344.9 ms`, `/?state=` redirect `184.0 ms`, CSS/JS `167.3–239.6 ms`; browser layout verified |
| Swiggy public OAuth metadata (5 hits) | `HTTP 200` | Warm `p50=307.6 ms` (token exchange `497.9 ms` on `2026-12-30`) |
| Local test suite (`pytest` and `ruff`) | `457 verified` | Disposable local PostgreSQL (`456 passed` + `13 passed` after fixing HTML-escape assertion in `test_ux_and_buttons.py`); `ruff`: `All checks passed!` (`7a38be1`) |

Full run-by-run log: [docs/test-log.md](docs/test-log.md). Live ordering stays turned off (`LIVE_CHECKOUT_ENABLED=false`).

## Safety

- **Real Swiggy data only.** Products, prices, bills, orders, and tracking come straight from Swiggy. The AI never writes them.
- **No blind retries.** If a cart change cannot be confirmed with Swiggy, Grocer tells you to check your cart instead of trying again.
- **Privacy.** Your Swiggy login is stored encrypted. Addresses and past orders are fetched live and never saved or sent to the AI. Phone numbers and emails are blocked before reaching the AI.

## Technical stack

Python, FastAPI, Neon PostgreSQL, Swiggy Instamart MCP, Telegram Bot API, Groq (`openai/gpt-oss-120b`), Vercel (website and sign-in redirect), and Render (backend).

## Status

All 8 phases are done for the single-user pilot with live ordering turned off. See [BUILD-TICKETS.md](BUILD-TICKETS.md).

Built by [Karan Wakhare](https://github.com/kwakhare5).
