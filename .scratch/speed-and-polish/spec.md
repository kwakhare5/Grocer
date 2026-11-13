# Speed, Fewer API Calls, and Message Polish

## Problem Statement

Grocer works end-to-end, but everyday replies do extra work and look plain on a phone:

1. Every database query opens a brand-new PostgreSQL TLS connection (no reuse), adding avoidable latency multiple times per Telegram message.
2. Obvious single-phrase messages like `"hi"`, `"cart"`, `"orders"`, `"addresses"`, and `"track order"` still call Groq AI before taking action.
3. Every product lookup, cart add, and reorder preview calls Swiggy `get_addresses` fresh, adding an extra round-trip plus Swiggy's 1-second pacing delay.
4. Telegram replies are unformatted plain text with inconsistent phrasing, and there is no measured before-vs-after benchmark for latency or API call counts.

## Solution

Keep this upgrade pass small, safe, and free-tier — zero new Python dependencies, zero database schema changes, and `LIVE_CHECKOUT_ENABLED=false`:

1. **Measure first:** Add a lightweight benchmark script that reports p50/p95 reply latency and exact outbound call counts (DB connects, Groq calls, Swiggy calls) for core flows so every gain is proven with real before-vs-after numbers.
2. **Reuse 1 database connection:** Share a thread-safe reusable PostgreSQL connection helper across connection storage and the Telegram inbox, reconnecting cleanly if a connection closes or fails.
3. **Exact whole-message shortcuts (0 Groq calls):** Match ~25 normalized full-message phrases (help, cart/bill, orders, addresses, tracking) directly in Python. Mixed or natural sentences (`"remove milk from cart"`, `"milk"`, `"doodh"`, `"add 2 bread"`) continue going to Groq.
4. **5-minute in-memory address cache:** Cache Swiggy's saved address response in memory for 5 minutes to skip repeat `get_addresses` calls on back-to-back searches/adds. Clear it immediately on address switch, `/disconnect`, reconnect, or restart, and bypass the cache before final cart writes.
5. **Telegram HTML formatting + crisp, friendly voice:** Format replies with safe Telegram HTML (`<b>` headers/totals, escaped Swiggy text, clean spacing) and one short, calm, helpful voice. Never let AI rewrite prices, items, or totals.

## User Stories

1. As a pilot operator, I want a repeatable benchmark reporting p50/p95 latency and exact DB/Groq/Swiggy call counts for core messages, so that I can prove real before-vs-after improvements instead of guessing.
2. As a shopper, I want Grocer to reuse its database connection safely across queries (auto-reconnecting if Neon drops an idle connection), so that replies feel snappier without adding dependencies.
3. As a shopper, I want exact quick messages like `"hi"`, `"cart"`, `"bill"`, `"mera cart"`, `"orders"`, `"addresses"`, and `"track order"` handled instantly in Python with zero Groq calls, while natural or mixed sentences still go to Groq safely.
4. As a shopper, I want back-to-back searches and adds to reuse my cached saved address list for up to 5 minutes so Grocer saves a Swiggy call and 1-second wait, while always refreshing on address switch, disconnect, reconnect, or restart (and bypassing cache before final cart writes).
5. As a shopper, I want product, cart/bill, order, tracking, and address replies formatted cleanly in Telegram HTML with bold headers/totals and proper escaping so product names with symbols never break rendering.
6. As a shopper, I want one short, warm, crisp voice for greetings, empty states, errors, and confirmations, with zero fluff and zero AI rewriting of prices, quantities, or totals.

## Implementation Decisions

- **No new dependencies, no schema changes, no checkout changes:** Pure Python standard library (`html.escape`, `threading`, `time`, `re`) and existing `psycopg`. Keep `LIVE_CHECKOUT_ENABLED=false`.
- **Reusable DB connection helper:** Small thread-safe helper wrapping one lazy `psycopg` connection with short connect/statement timeouts. On operational/interface error, close the broken connection cleanly, reconnect once on retry-safe reads or raise visibly without hiding write failures. Roll back uncommitted state on errors.
- **Exact whole-message fast path:** Normalize input (lowercase, strip whitespace, strip trailing `?`/`!`/`.` punctuation, collapse inner spaces) and match only against a fixed dictionary mapping whole phrases to existing **Interpretation** outcomes (`chat_help`, `cart_lookup`, `order_history`, `address_list`, `order_track`). Never use substring matching. Any phrase not in the table falls through to Groq unchanged.
- **5-minute in-memory address cache:** Store `(monotonic_expires_at, snapshot, addresses_envelope)` in memory inside the shopping coordinator. Invalidate immediately if the connection snapshot changes, if the user switches **Active Address**, on `reset_in_memory_state()` (`/disconnect` and reconnect), or on restart. Bypass cache (force fresh read) before final cart writes.
- **Telegram HTML formatting & voice:**
  - Escape every dynamic Swiggy string (`html.escape(..., quote=False)`) before wrapping labels/totals in `<b>...</b>` tags.
  - Attach `parse_mode: 'HTML'` only on normal `sendMessage` replies (never on `answerCallbackQuery` popups, which do not support HTML).
  - Keep existing fallback safety: if any reply is plain text without tags, HTML mode renders it identically.
  - Tighten static reply copy (greetings, empty states, errors, confirmations) into one short, crisp, friendly tone. Keep all price/item/total grounding 100% in Python.
- **Benchmark script:** Standalone script measuring warm latency (p50/p95 in ms) and exact call counts (DB connects, Groq HTTP calls, Swiggy HTTP calls) across core journeys (`hi`, `cart`, `milk`, `orders`, `addresses`), printing only aggregate metrics with zero secrets or personal data.

## Testing Decisions

- **Good tests verify external behavior only:** assert returned Telegram text/HTML/inline keyboards, escaped special characters (`<`, `>`, `&`), exact outbound call counts (zero Groq calls on shortcuts, cached vs fresh `get_addresses`, single DB connection reuse), and auto-reconnect on dropped DB connections.
- **Highest seams:**
  - DB helper boundary (disposable local PostgreSQL): reuses one connection across multiple queries, recovers cleanly after closing the connection, preserves existing concurrency/transaction guarantees.
  - Fast-path + address cache boundary (webhook + fake Groq/Swiggy HTTP): exact shortcuts make 0 Groq calls; `"remove milk from cart"` and `"show cart and checkout"` still hit Groq; second search within 5 minutes skips `get_addresses`; expiry, snapshot change, address switch, disconnect, and reconnect invalidate cache cleanly.
  - Formatting boundary (formatters + webhook): Swiggy strings containing `<`, `>`, `&`, `(`, `)` are safely escaped; `sendMessage` includes `parse_mode: 'HTML'`; `answerCallbackQuery` does not; totals and item names remain exact.
  - Benchmark script: runs cleanly and outputs aggregate metrics.

## Out of Scope

- Moving backend to Vercel serverless or Upstash Redis.
- External keep-alive monitors (Render free sleep stays as-is unless Karan adds one).
- Keyword/substring matching for shopping commands or write actions.
- LLM rewriting of prices, pack sizes, carts, or bills.
- Phase 7 checkout / payments (`LIVE_CHECKOUT_ENABLED=false`).

## Further Notes

- Domain terms follow `GLOSSARY.md`: **Confirmed Connection**, **Active Address**, **Interpretation**, **Cart Lookup**, **Order Lookup**, **Grounded Reply**.
- Live Render deploy of these upgrades requires separate approval after local verification.
