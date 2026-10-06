# More Shopping — Part 1: Capability Map & Multi-Item Cart (Phase 5)

## Problem Statement

Grocer can search for one product, view the verified cart and bill, add or remove one item, and clear the cart with a button tap. However, shoppers naturally ask for a few items at once (like *"add milk and bread"* or *"remove eggs and curd"*), which Grocer currently refuses. At the same time, we do not yet know the full list of non-cart tools Swiggy Instamart exposes (for addresses, order history, tracking, reorders, and support), so building those flows before checking would risk inventing unsupported features.

## Solution

1. **Check every Swiggy capability first (read-only, temporary):** Add a temporary, secret-protected **read-only** diagnostic endpoint (same pattern as Phases 3 & 4, removed before closing Part 1) that calls `tools/list` and records every advertised Swiggy MCP tool name and its redacted input schema — zero account writes and zero personal data printed or stored.
2. **Add multiple items in one message (up to 3):** Let shoppers say things like *"add milk and bread"* or *"add 2 milk and 1 brown bread"*. Read the live cart once, look up each requested item, combine all unambiguous in-stock items into **one** batched `update_cart` call, re-read the live cart, show inline buttons for any unclear items (keeping each item's buttons independently usable), and report a grounded per-item summary plus the verified updated cart and bill.
3. **Remove multiple items in one message (up to 3):** Let shoppers say things like *"remove milk and bread"* or *"remove 1 milk and eggs"*. Match each requested item against the live cart, combine all unambiguous removals into **one** batched `update_cart` call (using the verified empty-list payload if the last item is removed), re-read the live cart, show inline buttons for ambiguous lines, and report honest results for missing items.
4. **Stay simple, safe, and stateless:** Cap batches at **3 items per message**, refuse mixed actions (like *"add milk and remove bread"* or *"add milk and checkout"*), keep zero new database tables, never auto-retry an **Uncertain Write**, keep `LIVE_CHECKOUT_ENABLED=false`, and delete the temporary probe before Part 1 closes.
5. **Scope Part 2 from real evidence:** Once the capability probe reports what Swiggy actually supports, agree with Karan on the order for saved addresses, order history, delivery tracking, reorders, and support — returning honest **Unsupported Read** replies for anything Swiggy does not offer.

## User Stories

1. As a pilot operator, I want a temporary, secret-protected, read-only check that lists every Swiggy Instamart MCP tool name and input schema, so that we only build flows Swiggy actually supports.
2. As a pilot operator, I want the capability check to return zero personal data, zero product/order values, zero IDs, and zero write calls, and to be removed before Part 1 closes.
3. As a shopper, I want to say *"add milk and bread"* or *"add 2 Amul Taaza 1L and 1 brown bread"* in everyday chat (English or Hinglish), so that I can build my cart faster without sending separate messages.
4. As a shopper, I want omitted per-item add quantities to default to `1`, so that natural phrasing works immediately.
5. As a shopper, I want a clear message with **4 or more items** to politely ask me to split it into batches of up to 3 items, without calling Swiggy writes.
6. As a shopper, I want mixed requests (such as *"add milk and remove bread"*, *"add milk and clear cart"*, or *"add milk and checkout"*) to be refused or clarified safely with zero cart writes.
7. As a shopper, I want unambiguous in-stock items in a multi-item add to be applied together in **one** cart update, preserving every item already in my cart.
8. As a shopper, I want Grocer to still apply clear in-stock items even when another item in the same message is unclear or out of stock, showing inline buttons for the unclear item and an honest note for the unavailable item.
9. As a shopper, I want inline buttons for multiple unclear items in one message to stay independently usable (tapping one item's button must not invalidate the other item's buttons, and each tap must re-read the live cart so nothing overwrites the earlier tap).
10. As a shopper, I want duplicate requests for the same product in one message (for example, *"add milk and Amul Taaza 500ml"* or *"add milk and milk"*) to be summed accurately and checked against Swiggy's `maxQuantity` without losing counts.
11. As a shopper, I want invalid per-item quantities (`0`, negative, fractional, or above `maxQuantity`) to block that item honestly without silently dropping existing cart items or writing invalid counts.
12. As a shopper, I want to say *"remove milk and bread"* or *"remove 1 milk and eggs"* to remove up to 3 items from my current cart in one message.
13. As a shopper, I want missing items in a multi-item remove to be reported honestly while still removing the valid matched items in one cart update.
14. As a shopper, I want removing the last remaining items in my cart to follow Swiggy's verified empty-list cart contract and show an empty verified cart reply.
15. As a shopper, I want every multi-item response to show a short grounded per-item status summary followed by Swiggy's full untruncated verified cart and bill (never truncated mid-reply).
16. As a shopper, I want any failed write, timeout, malformed response, or failed post-write cart read to be reported honestly as an **Uncertain Write** (telling me to check my cart), never retried blindly, never claiming partial success, and never showing follow-up write buttons for that uncertain batch.
17. As a shopper, I want Swiggy rate limits (`429` / `-32000`) and expired/revoked connections to follow existing rate-limit and refresh-first-then-reconnect flows safely.
18. As a shopper, I want **Chat Help**, **Unsupported Read**, and **Blocked Write** replies to reflect what Grocer supports after Part 1 (product lookup, cart/bill check, add/remove 1–3 items, clear cart with button tap) and what stays disabled or pending (addresses, orders, tracking, reorders, support, checkout).
19. As a pilot operator, I want zero new dependencies, zero database schema changes, paced live Groq evaluations (`>= 25s` apart), and live checkout kept locked (`LIVE_CHECKOUT_ENABLED=false`).
20. As a pilot operator, I want separate explicit approval before deploying the probe, running paced live Groq eval, and executing any real multi-item Swiggy write, with dated redacted evidence recorded in `STATUS.md`.

## Implementation Decisions

- **Temporary read-only capability probe:** Add a secret-protected `POST /internal/phase5-probe` route (constant-time webhook secret check, disabled when hosted mode is off, removed in Ticket 04). Calls only `tools/list` on Swiggy's MCP endpoint (zero writes, zero PII). Returns only tool names and redacted input schema structure (property names, types, enum/format metadata if structural, required flags, and total tool count). Do not call write tools or return sample account data.
- **Strict single-turn interpretation contract (backward-compatible):**
  - Keep existing single-item `cart_add` / `cart_remove` (`query`, `quantity`) working cleanly.
  - Extend the strict Groq JSON schema to represent up to **3 items** for one intent (`cart_add` or `cart_remove`) with each entry carrying a normalized product `query` and optional positive integer `quantity` (or `null`).
  - Route **4+ items** to **Clarification** asking the user to send at most 3 items at a time.
  - Reject extra fields, tool calls, fractional/zero/negative quantities (if any item in the batch has an invalid quantity, route safely to **Clarification**), and mixed-intent requests (`add + remove`, `add + clear`, `add + checkout` -> **Clarification** or **Blocked Write**).
  - Keep orders, tracking, support, and address listing as **Unsupported Read** until Part 2 builds the tools confirmed by Ticket 01.
- **Single batched `update_cart` call (minimizing timeouts & partial writes):**
  - Reuse Swiggy's verified `update_cart` `items: array` contract and `cart_item_arg()` helper.
  - Read fresh `get_cart` once before dispatching writes; if any existing cart item lacks required write identifiers or has invalid quantity, refuse to write the entire batch rather than silently dropping it.
  - For **multi-item add**: call `search_products` for each item (1–3 calls, respecting the client's 1.0s serial spacing), classify each item as `ready`, `ambiguous` (up to 3 in-stock candidates), or `skipped` (no match, out of stock, or `maxQuantity` exceeded). Sum quantities when two ready items resolve to the same `spinId` before checking `maxQuantity`.
  - For **multi-item remove**: match each item against fresh `get_cart`, classify as `ready`, `ambiguous` (up to 3 matching cart lines), or `skipped` (not in cart). Deduplicate/sum when two ready entries target the same `spinId` before computing remaining quantity (`<= 0` removes the line; `items: []` if cart becomes empty).
  - If at least one item is `ready`, dispatch **one** `update_cart` call via the explicit write-only path (`call_cart_write`), then **one** fresh `get_cart` re-read. Never retry writes automatically.
  - On write failure, timeout, malformed response, or failed post-write `get_cart`: return an **Uncertain Write** reply telling the user to check their cart, and omit follow-up choice buttons from that reply.
- **Independent in-memory choice button groups (no DB migration):**
  - Today, storing a new set of cart-choice buttons cancels and overwrites all previous cart choices in memory. Upgrade in-memory choice tracking so each choice token expires independently after 10 minutes (with daemon cleanup timer) without wiping still-valid buttons from other items in the same message (or prior unexpired choices).
  - Keep callback prefixes (`ca_`, `cr_`, `cc_`), one-use consumption, connection-snapshot binding, allowed-sender/private-chat checks, and untruncated normal-message replies unchanged.
  - For messages with 2+ ambiguous items, render clearly labeled inline button rows in a single Telegram message (keeping button text concise and `callback_data` within Telegram's 64-byte limit).
  - When a user taps any `ca_` or `cr_` button, it continues to re-read fresh `get_cart`, apply that one exact item, and re-read the cart — so tapping two buttons sequentially preserves both edits cleanly.
- **No new deps, no schema changes, no checkout:** Zero new packages, zero database migrations, no personal addresses/orders sent to Groq or persisted in Neon, and `LIVE_CHECKOUT_ENABLED=false` enforced.

## Testing Decisions

- **Good tests assert external behavior only** — inspect returned Telegram messages, inline keyboards, callback behavior, outbound Swiggy HTTP method/payload sequences, zero unintended writes, and **Uncertain Write** reporting. Do not mock internal project modules or assert exact LLM prompt wording.
- **Highest seams (matching existing repository prior art):**
  - **Capability-probe HTTP boundary** (TestClient + disposable PostgreSQL + fake Swiggy HTTP): secret rejection (`403`), disabled-mode rejection, zero write calls, only `tools/list` called, and zero leakage of synthetic personal strings/values.
  - **Conversation interpretation boundary** (unit + fake Groq HTTP): 2-item and 3-item `cart_add` / `cart_remove` parsing, optional per-item quantities, 4+ item **Clarification**, invalid/fractional/zero/negative per-item quantities, mixed-intent refusals, and zero checkout/order write leaks.
  - **End-to-end multi-item cart flows through shopping and Telegram webhook** (disposable local PostgreSQL + fake Swiggy/Groq HTTP + shared cart fakes):
    - Multi-item add: 2–3 clear items applied in **one** batched `update_cart` preserving existing cart; partial success (clear item added + ambiguous item shows `ca_` buttons + missing/out-of-stock item noted); 2 ambiguous items keep independent button sets (tapping one does not expire the other, tapping both preserves both items); duplicate `spinId` summed and `maxQuantity`-checked; missing identifier on existing cart line refuses entire batch; **Uncertain Write** on write failure or failed post-write read (zero blind retry, no follow-up write buttons); untruncated full cart + bill reply.
    - Multi-item remove: 2–3 clear removals applied in **one** batched `update_cart` preserving unaffected lines; removing all items sends `items: []`; partial success (missing item noted, ambiguous line shows `cr_` buttons, valid line removed); duplicate target summed cleanly; **Uncertain Write** handled honestly.
    - Existing single-item Phase 4 tests stay green with zero regressions.
  - **Live evaluation & online proof (separate approval required):** Extend `scripts/eval_groq.py` (`PACING_SECONDS = 25` unchanged) with synthetic multi-item add/remove, 4+ item split **Clarification**, and mixed-intent refusals (`0` write leaks). Obtain separate approval for Render deploy/probe run, probe removal (`HTTP 404`), paced live Groq eval, and any real multi-item Swiggy write.

## Out of Scope

- Saved address listing/switching, order history, delivery tracking, reorders, and support — scoped in Phase 5 Part 2 immediately after Ticket 01 reveals Swiggy's real tool list.
- Exact `"set X to N"` edits.
- Mixed actions in one message (e.g., `"add milk and remove bread"`).
- Checkout, payment, and the ₹1,000 all-in cap — Phase 7 (`LIVE_CHECKOUT_ENABLED=false`).
- Short-term conversation memory or database caching of addresses/orders.
- Key rotation (`GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, `GROCER_TELEGRAM_TOKEN`) — tracked as an operator action before live calls.

## Further Notes

- Domain vocabulary follows `GLOSSARY.md` (**Cart Change**, **Cart Clear**, **Uncertain Write**, **Cart Lookup**, **Product Lookup**, **Clarification**, **Blocked Write**, **Unsupported Read**, **Chat Help**, **Grounded Reply**).
- Note on existing code: `app/shopping.py` currently replaces `_cart_choices` wholesale on each `_store_cart_choices` call, which Ticket 02 fixes so multiple ambiguous items in one message can keep independently usable buttons.
- Note on local test environment: Docker Desktop must be running with the disposable local PostgreSQL container on port `51828` before executing DB tests.
