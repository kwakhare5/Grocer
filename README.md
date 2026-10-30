<p align="center">
  <img src="app/site/logo.svg" alt="Grocer logo" width="64" height="64">
</p>

<h1 align="center">Grocer</h1>

<p align="center">Swiggy Instamart on Telegram. Everyday grocery shopping by text.</p>

- **Website:** https://grocerr.vercel.app
- **Bot:** https://t.me/Grocerr_bot
- **Status:** Search, cart, addresses, orders, tracking, reorder preview, and support handoff are live. Checkout is locked (`LIVE_CHECKOUT_ENABLED=false`).

## How it works

1. Sign in with Swiggy from the website (OAuth callback handled via Vercel).
2. Confirm the link by tapping the button in `@Grocerr_bot`.
3. Shop by text — Swiggy stays the source of truth for every product, price, cart, and order.

## What works

- **Product lookup:** English, Hinglish, and typo-tolerant search (*"doodh kitne ka hai"*, *"amul taza 500ml"*).
- **Cart & bill:** View current items and verified Swiggy bill (*"show my cart"*).
- **Cart edits:** Add or remove 1–3 items at a time (*"add milk and bread"*), or clear with a fresh button tap.
- **Addresses:** List saved addresses and pick an in-memory Active Address (*"show my addresses"*).
- **Orders & tracking:** Read-only latest 1–3 past orders and delivery status (*"show my orders"*, *"track my order"*).
- **Reorder preview:** Check up to 3 items from your last order with zero auto-write; confirm with a button tap (*"reorder my last order"*).
- **Support:** Honest handoff to the Swiggy app for refunds, cancellations, and order issues.
- **Disconnect:** Send `/disconnect` in Telegram and tap confirm.

## Safety

- **No invented data:** Products, prices, bills, orders, and tracking come strictly from Swiggy — never written by the LLM (`openai/gpt-oss-120b` on Groq).
- **No blind retries:** Unconfirmed cart updates are reported as uncertain and never retried automatically.
- **Privacy:** Credentials stay encrypted in Neon PostgreSQL; addresses and order history are fetched live and never stored or sent to Groq. Phone numbers and emails are blocked before reaching the LLM.

## Architecture

```text
Telegram (@Grocerr_bot)
   │
   ▼
Render (FastAPI backend) ◄── OAuth callback ── Vercel (grocerr.vercel.app)
   ├── Groq (openai/gpt-oss-120b)   intent only; never calls Swiggy or sees PII
   ├── Neon PostgreSQL              encrypted Swiggy tokens + update dedup
   └── Swiggy Instamart MCP         source of truth for products, cart, orders
```

## Stack

Python, FastAPI (Render) · Static HTML/CSS/JS (Vercel) · Neon PostgreSQL · Swiggy Instamart MCP · Telegram Bot API · Groq (`openai/gpt-oss-120b`).

## Roadmap

Phases 1–5 are done. Phases 6–8 (privacy/multi-user, locked checkout, qualification) are tracked in [BUILD-TICKETS.md](BUILD-TICKETS.md).

Built by [Karan Wakhare](https://github.com/kwakhare5).
