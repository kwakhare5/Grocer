# More Shopping — Part 2: Addresses, Orders, Tracking, Reorder & Support (Phase 5)

## Problem Statement

With Part 1 complete, Grocer can look up products, view the verified cart and bill, add or remove 1–3 items at a time, and clear the cart with a button tap. However, shoppers still cannot ask to see or switch their saved delivery address, check recent past orders, track an active delivery, preview a reorder from a past order, or get an honest answer about customer support. At the same time, we do not yet know the exact reply shapes Swiggy Instamart returns for orders, tracking, or whether saved addresses include coordinates (`lat`/`lng`).

## Solution

1. **Verify Swiggy's real reply shapes first (read-only, temporary):** Add a temporary, secret-protected **read-only** diagnostic endpoint (removed before Part 2 closes) that reads `get_addresses`, `get_orders` (recent and active-only), and conditionally `get_delivery_status` / `track_order` — emitting only redacted field names, primitive types, and list lengths with zero writes and zero personal data.
2. **Saved addresses & in-memory Active Address:** Let shoppers list their saved addresses and tap an inline button to pick an **Active Address** kept in memory until they switch again, disconnect, or the server restarts. Never edit, create, or delete addresses on Swiggy, never auto-clear the cart on store mismatch, never store addresses in the database, and never send addresses to the language model.
3. **Read-only order history:** Show the latest 1–3 past orders fetched live from Swiggy on demand, distinguishing empty history from failed reads, with zero database storage and zero order details sent to the language model.
4. **Read-only delivery tracking:** Check for active deliveries; read verified status for the active or selected order (with inline buttons if multiple active orders exist), reply honestly when no delivery is active, and never invent ETAs, rider details, or missing fields.
5. **Two-step safe Reorder Preview (up to 3 items):** For *"reorder my last order"*, check up to **3 items** against live stock and current prices with **zero cart writes** (keeping webhook replies fast and matching Part 1's multi-item cap). Show available items, unavailable/unclear items, and an honest warning if the order had more than 3 items. Only after a fresh inline button tap, add the clear available items in one batched `update_cart` call preserving existing cart items and handling **Uncertain Write** safely.
6. **Honest Support handoff:** For refunds, cancellations, missing items, or order complaints, reply clearly that Swiggy does not expose customer support tools and point the shopper to the Swiggy app — never call `report_error`.
7. **Clean up and prove:** Delete the temporary probe, update help/refusal copy, extend the paced live Groq evaluation (`25s` spacing), verify locally first, and record redacted live proof in `STATUS.md` after separate operator approvals.

## User Stories

1. As a pilot operator, I want a temporary, secret-protected, read-only check that records the exact redacted reply shapes of `get_addresses`, `get_orders`, `get_delivery_status`, and `track_order`, so that we build strictly against real Swiggy data without guessing.
2. As a pilot operator, I want the reply-shape check to emit zero personal data (no names, phones, addresses, coordinates, order IDs, amounts, or tokens), perform zero writes, and be deleted before Part 2 closes.
3. As a shopper, I want to say *"show my addresses"* or *"change delivery address"* and see my saved Swiggy addresses as inline buttons so that I can choose where to shop.
4. As a shopper, I want tapping a saved address button to set my **Active Address** in memory for later searches, cart adds, and reorder previews without altering my Swiggy account default — staying active across routine token refreshes.
5. As a shopper, I want my **Active Address** to reset cleanly if I disconnect, reconnect a Swiggy account, or the server restarts (or fall back if Swiggy no longer lists that address), and never auto-clear my cart if the store changes.
6. As a shopper, I want Grocer to refuse creating, editing, or deleting Swiggy addresses in chat and honestly direct me to the Swiggy app.
7. As a shopper, I want to ask *"show my orders"* or *"what was my last order?"* and see my latest 1–3 past orders fetched live from Swiggy with verified dates, item summaries, statuses, and totals (only fields Swiggy actually returns).
8. As a shopper, I want an empty order history to be clearly distinct from a failed Swiggy read, and I want zero order snapshots stored in the database or sent to the AI.
9. As a shopper, I want to ask *"track my order"* or *"where is my delivery?"* and see verified live status for my active order without invented ETAs or rider details.
10. As a shopper, I want inline selection buttons if I have more than one active order, and an honest *"no active delivery"* reply (optionally showing the latest order's status) if nothing is out for delivery.
11. As a shopper, I want to say *"reorder my last order"* and first receive a read-only **Reorder Preview** (zero cart writes) checking up to **3 items** for live availability and current prices.
12. As a shopper, I want the **Reorder Preview** to honestly list unavailable, out-of-stock, or ambiguous items (never guessing a variant on a write) and tell me clearly if the past order contained more than 3 items.
13. As a shopper, I want clear available items from a **Reorder Preview** to be added only after I tap a fresh, one-use, snapshot-bound inline confirmation button (typing `"yes"` never adds).
14. As a shopper, I want confirming a reorder to preserve existing cart items, dispatch **one** batched `update_cart` call, re-read the live cart, and report any unconfirmed update or failed re-read as an **Uncertain Write** without blind retries.
15. As a shopper, I want to ask for a refund, cancellation, missing-item help, or order complaint and receive an honest reply pointing me to the Swiggy app, without misusing Swiggy's internal `report_error` tool.
16. As a shopper, I want **Chat Help**, **Unsupported Read**, and **Blocked Write** replies to accurately reflect what Grocer supports after Part 2 (product lookup, cart/bill, add/remove 1–3 items, clear cart with tap, saved address selection, order history, tracking, reorder preview with tap) and what stays disabled or unsupported (create/delete/edit address, customer support/refunds/cancellations, checkout).
17. As a pilot operator, I want zero new dependencies, zero database migrations, `LIVE_CHECKOUT_ENABLED=false`, paced live Groq eval (`>= 25s` apart), and separate operator approvals before deploying, running the probe, running live eval, or performing a real reorder cart write.

## Implementation Decisions

- **Temporary read-only reply-shape probe:** Secret-protected `POST /internal/part2-probe` (constant-time webhook secret check, disabled when hosted mode is off, removed in Ticket 07). Uses read-only Swiggy calls only (`get_addresses`, `get_orders` with `count: 3`, `get_orders` with `activeOnly: true, count: 1`, and conditionally `get_delivery_status` / `track_order` only when required arguments are returned). Emits only structural metadata (keys, primitive types, list lengths, boolean presence flags like `hasLatLng`) — never values, names, phones, addresses, coordinates, IDs, or totals.
- **Modular layout (matching the split shopping architecture):** Place Part 2's saved-address, order-history, tracking, and reorder-preview flows in a dedicated mixin module alongside the existing session and cart-action modules (keeping cart-write logic focused on mutations). Reuse the existing per-group independent 10-minute button timer store for `sa_`, `to_`, and `ro_` buttons.
- **Explicit read-only allowlist & result parsing:** After Ticket 01 verifies schemas and reply shapes, allowlist `get_orders`, `get_delivery_status`, and `track_order` in the read-only client helper and extend tool-result parsing to recognize their verified envelope shapes. Keep `create_address`, `delete_address`, `report_error`, `add_gift_pack_to_cart`, `get_payment_options`, `checkout`, `check_payment_status`, and `confirm_order` strictly blocked. Keep `your_go_to_items` deferred out of Part 2.
- **Strict single-turn interpretation contract:** Extend the strict Groq intent set with clean read/preview intents:
  - `address_list`: list/switch saved delivery addresses (all other fields `null`).
  - `order_history`: read recent past orders (all other fields `null`).
  - `order_track`: read delivery status for active/selected order (all other fields `null`).
  - `reorder_preview`: read-only preview of last order items (all other fields `null`; never treated as a write).
  - `support_handoff`: refunds, cancellations, missing items, or order complaints (all other fields `null`).
  - Update the system guidance so `"reorder..."` routes to `reorder_preview` and `"cancel..."`/refunds/complaints route to `support_handoff`, while checkout, payment, and address create/edit/delete stay strictly in `write_blocked`. Keep personal contact blocking intact so zero addresses, phones, emails, or order snapshots ever reach Groq.
- **In-memory Active Address (survives token refreshes):**
  - Store the selected **Active Address** (`address_id`) in single-process memory inside the shopping coordinator — **not** bound to raw encrypted credential snapshot bytes, so routine hourly token refreshes never wipe it.
  - Explicitly clear **Active Address** whenever the user disconnects (`d_` callback), reconnects (new Swiggy connection saved via confirmation callback), or the process restarts.
  - Before reusing it for product lookups, single/multi-item adds, or reorder previews, verify the ID still appears in the fresh `get_addresses` response (falling back to Swiggy's default/only/button prompt if missing). Leave `remove` and `clear` address-less since Swiggy's cart is already store-scoped.
  - Distinct callback prefix `sa_` for switching addresses (one-use, 10-minute expiry, snapshot-bound, allowed sender only, routed as a normal message rather than the 200-char `a_` popup).
  - Never auto-clear the cart when switching addresses or on store mismatch.
- **Stateless Order Lookup & Tracking:**
  - Fetch `get_orders` live on demand; format at most the latest 1–3 orders strictly from verified returned fields (no personal contact/address lines, no DB writes).
  - For tracking, check `activeOnly: true` first; if 0 active orders, reply honestly that there is no active delivery (plus verified status of latest order if available). If 1 active order, call `get_delivery_status` (and `track_order` only if Ticket 01 confirms coordinates are available and it adds useful verified status). If 2+ active orders, store opaque order IDs in short-lived 10-minute in-memory `to_` button groups (allowed sender, one-use, snapshot-bound) and read status on tap.
- **Two-step Reorder Preview (no auto-write, 3-item cap):**
  - Read fresh `get_orders` (latest order) to extract item names and quantities; cap preview at **3 items** (matching Part 1's cap and staying safely inside synchronous Telegram webhook timing; honestly note if the past order had more).
  - Look up each item via `search_products` using the **Active Address** (or default/only/selected address) — **zero** `update_cart` calls during preview.
  - Classify each item as clear in-stock (single match), ambiguous (do not guess), or unavailable/out-of-stock.
  - If at least one clear in-stock item exists, store those exact candidates (`spinId`, `skuId`, qty, `maxQuantity`) in a fresh, one-use, 10-minute, snapshot-bound `ro_` button group and show one **Add available items** button. Typing `"yes"` never triggers a write.
  - On tap, read fresh `get_cart`, verify identifiers and `maxQuantity`, preserve existing cart items, send **one** batched `update_cart` call, re-read the live cart, and treat any failure/timeout/failed re-read as an **Uncertain Write** (no blind retry).
- **Honest Support handoff:** Return a concise grounded reply pointing the user to the Swiggy app for refunds, cancellations, missing items, or order issues — zero Swiggy calls.
- **Distinct webhook callback prefixes:** Add `sa_`, `to_`, and `ro_` alongside existing `ca_`, `cr_`, `cc_` so every Part 2 button acknowledges promptly and replies as a normal untruncated Telegram message.
- **No new deps, no schema changes, no checkout:** Zero new packages, zero DB migrations, `LIVE_CHECKOUT_ENABLED=false`.

## Testing Decisions

- **Good tests assert external behavior only** — check returned Telegram messages, inline keyboards, callback expiry/replay/wrong-sender rejections, outbound Swiggy HTTP call sequences, zero unintended writes, and zero personal data leaks. Do not mock internal project modules or assert exact LLM prompt wording.
- **Highest seams (matching repository prior art):**
  - **Reply-shape probe HTTP boundary** (TestClient + disposable PostgreSQL + fake Swiggy HTTP): secret rejection (`403`), disabled mode (`404`), zero write calls, and zero leakage of synthetic names/phones/addresses/coords/order IDs.
  - **Swiggy client allowlist boundary** (fake HTTP): read-only path allows `get_orders`, `get_delivery_status`, `track_order` only after Ticket 01 and continues rejecting `create_address`, `delete_address`, `report_error`, and all checkout/payment tools.
  - **Conversation interpretation boundary** (unit + fake Groq HTTP): validates `address_list`, `order_history`, `order_track`, `reorder_preview`, `support_handoff`, keeps address edits and checkout in `write_blocked`, and keeps phone/email privacy block active.
  - **End-to-end Telegram webhook flows** (disposable PostgreSQL + fake Swiggy/Groq HTTP):
    - Saved addresses: list shows `sa_` buttons, tap sets **Active Address** (reused on next search/add/add_many, survives a token refresh), missing-from-Swiggy ID falls back cleanly, disconnect/reconnect resets it, no address lines sent to Groq, no cart auto-clear, `remove`/`clear` stay address-less.
    - Order history: 1–3 recent orders formatted strictly from verified fields, empty vs. failed vs. expired/rate-limited distinct, zero PII leakage.
    - Delivery tracking: 1 active order reads verified status, 2+ shows `to_` buttons (one-use/expired/wrong-sender checked), 0 active orders returns honest no-active-delivery message, missing ETA/rider fields never invented.
    - Reorder preview: preview makes zero writes, caps at 3 items with honest overflow notice, marks unavailable/ambiguous honestly, text `"yes"` writes nothing, `ro_` tap adds only clear items in one batched `update_cart` preserving existing cart, **Uncertain Write** handled cleanly with zero blind retry.
    - Support: returns honest Swiggy-app handoff with zero Swiggy calls (never calls `report_error`).
  - **Bulk live eval & online proof (separate approval required):** Extend `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) with all 5 new intents plus address-edit refusal; confirm `0` write leaks. Obtain separate approvals for probe deploy/run, probe removal `HTTP 404`, live eval, and any real reorder cart write.

## Out of Scope

- Creating, editing, or deleting Swiggy addresses (`create_address`, `delete_address`).
- `your_go_to_items` frequent-items shortcut (deferred).
- Calling `report_error` for customer support, refunds, or order cancellations.
- Checkout, payment, and the ₹1,000 cap — Phase 7 (`LIVE_CHECKOUT_ENABLED=false`).
- Database caching/storage of addresses or order snapshots.
- Key rotation (`GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, `GROCER_TELEGRAM_TOKEN`) — tracked as an operator security action before live calls.

## Further Notes

- Domain vocabulary follows `GLOSSARY.md` (**Active Address**, **Order Lookup**, **Reorder Preview**, **Cart Change**, **Uncertain Write**, **Clarification**, **Blocked Write**, **Unsupported Read**, **Chat Help**, **Grounded Reply**).
- **Blocked Write** and **Clarification** in `GLOSSARY.md` are already updated for current capabilities; Ticket 07 will narrow **Unsupported Read** so it covers only genuinely unsupported/deferred requests.
- Local disposable PostgreSQL container (`grocer-synthetic-hosted-runtime`) requires Docker Desktop running before DB-backed tests execute.
