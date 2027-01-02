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

All live rows below were measured directly from non-PII Render timing logs (`LIVE_CHECKOUT_ENABLED=false`). The newest run (`2027-01-01`, commit `76fc86a`) ran with `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` (`26/26` webhooks `ok`, `25/25` Swiggy `ok`, `0` errors, `0` `429`s). Stages not hit in that shortcut-only run keep their `2026-12-31` `1.0 s` post-rollout numbers (`d1c4acd` + `7a38be1`, `34/34` webhooks `ok`, `0` `429`s):

| Real production stage (Render → providers) | Baseline `p50` (`9714471`, `n=30`) | After `p50` (`0.5 s`, `76fc86a`) | Calls (`ok`) |
| --- | ---: | ---: | --- |
| **End-to-end webhook (button taps)** | `2,444.8 ms` | **`809.7 ms`** | `2/2` (`max=979.3 ms`; `1.0 s`: `894.9 ms`, `n=15`) |
| **End-to-end webhook (messages)** | `2,316.3 ms` | **`584.5 ms`** | `24/24` (`max=1,916.4 ms` cold; `1.0 s`: `977.9 ms`, `n=19`) |
| Telegram `sendMessage` | `901.0 ms` | **`378.6 ms`** | `26/26` (`max=703.0 ms`) |
| Telegram `answerCallbackQuery` (parallel, `3 s` cap) | `~900 ms` serial* | **`328.8 ms`** | `2/2` (`ack_ok=True`; `1.0 s`: `365.0 ms`, `n=15`) |
| Neon PostgreSQL inbox (`db_in` + `db_out`) | `20.7 ms` | **`11.4 ms`** | `26/26` (`max=20.0 ms`) |
| Swiggy `get_cart` | `704.7 ms` | **`258.3 ms`** | `13/13` (`max=378.5 ms`) |
| Swiggy `get_addresses` | `323.4 ms` | **`121.1 ms`** | `5/5` (`min=107.2 ms`) |
| Swiggy `get_orders` | `487.2 ms` | **`259.2 ms`** | `5/5` (`min=126.8 ms`) |
| Swiggy `clear_cart` *(1.0 s run)* | `406.4 ms` | **`257.0 ms`** | `2/2` (`min=153.3 ms`) |
| Swiggy `update_cart` *(1.0 s run)* | `469.6 ms` | `696.0 ms` | `2/2` (small sample) |
| Swiggy `search_products` *(0.5 s follow-up / 1.0 s)* | `1,071.4 ms` | **`804.0 / 856.2 ms`** | `1/1` (`0.5 s`), `3/3` (`1.0 s`) |
| Swiggy cold handshake (`initialize` / `tools/list`) | `586.6 / 669.3 ms` | **`328.0 / 285.7 ms`** | `1/1` each |
| Groq `openai/gpt-oss-120b` (live on Render, *1.0 s run*) | `546.0 ms` | **`408.5 ms`** | `10/10` (`max=587.1 ms`) |

*\*Baseline had 1 `13.3 s` callback-ack wait; `0` errors in all runs.*

| Live check (`2026-12-31` – `2027-01-01`) | Result | Notes |
| --- | --- | --- |
| Groq pure holdout eval (`scripts/eval_groq.py`, `144` baseline → `50`-case core) | **`137/144 (95.1%)`** | `intent_fails=5`, `field_fails=2`, `write_leaks=1` (prompt injection caught by 3-lock gate); `p50=501.7 ms` (`p95=828.7 ms`). Suite trimmed to `50` curated non-shortcut cases (`--pacing 16` default) |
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
