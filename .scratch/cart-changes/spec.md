# Cart Changes (Phase 4)

## Problem Statement

Grocer can search Swiggy Instamart for one product and show the current cart and bill, but any request to add an item, remove an item, or empty the cart is still blocked. Because changing a real cart can easily pick the wrong brand or pack size, wipe existing items, or double-add after a flaky network call, every change must stay grounded in real Swiggy data with clear safeguards.

## Solution

1. **Verify Swiggy's live write contracts first:** Add a temporary, secret-protected **read-only** capability probe on the hosted service (zero account writes, removed before closing the phase) to record Swiggy's real `update_cart` and `clear_cart` input schemas plus the redacted variation identifier shape from `search_products`.
2. **Add one item safely:** Understand clear single-item add requests (`"add milk"`, `"add 2 Amul Taaza 1L"`), default missing quantities to `1`, auto-add only when one in-stock variant unambiguously matches, and otherwise show up to 3 inline Telegram option buttons (name, pack size, price) instead of guessing. Always read the live cart before and after updating so existing items are preserved and the user sees Swiggy's verified updated cart and bill.
3. **Remove one item safely:** Understand single-item remove requests (`"remove milk"`, `"remove 1 milk"`), match directly against items currently in the cart (showing up to 3 buttons if multiple cart lines match), preserve all remaining items, and re-read the live cart after updating.
4. **Clear the cart with a button tap:** Understand clear-cart requests, verify the cart is non-empty, and require a fresh one-use, snapshot-bound inline Telegram confirmation button before emptying the cart (text `"yes"` never clears). Re-read the live cart afterward.
5. **Prove locally first, then gate each real write:** Build and prove every success, ambiguity, missing-data, and **Uncertain Write** path against disposable local PostgreSQL and boundary fakes before requesting separate approval for each live Swiggy write slice: add → remove → clear.

## User Stories

1. As a shopper, I want to say `"add milk"` or `"add 2 Amul Taaza 1L"` in everyday chat (English or Hinglish) so that I can build my Swiggy cart without switching apps.
2. As a shopper, I want an omitted add quantity to default to `1`, so that simple requests feel natural.
3. As a shopper, I want `"add 2 milk"` when `1` is already in my cart to add `2` more (total `3`), so that the phrasing matches normal expectations.
4. As a shopper, I want Grocer to show up to 3 in-stock options as inline buttons (name, pack size, price) when my add request matches multiple brands or pack sizes, so that it never guesses the wrong item on a real cart write.
5. As a shopper, I want an unambiguous single in-stock match (or a tapped option button) to add immediately without an extra confirmation tap, so that clear requests stay fast.
6. As a shopper, I want unavailable or out-of-stock products to return an honest reply without touching my cart, so that nothing unexpected is added.
7. As a shopper, I want invalid quantities (`0`, negative, fractional, or above Swiggy's returned `maxQuantity`) to be rejected honestly with zero cart writes.
8. As a shopper, I want adding one item to preserve every item already in my Swiggy cart, never silently dropping items whose identifiers are missing or unreadable.
9. As a shopper, I want to see a short grounded header (e.g., `"Added Amul Taaza (1 L) × 1."`) followed by the full re-read verified cart and bill from Swiggy, never truncated mid-reply.
10. As a shopper, I want to say `"remove milk"` (removes the whole line) or `"remove 1 milk"` (lowers the count by 1, removing the line if it reaches 0) to edit what is already in my cart.
11. As a shopper, I want Grocer to match removals against items actually in my cart and show up to 3 inline buttons if more than one cart line matches.
12. As a shopper, I want removing an item that is not in my cart (or from an empty cart) to reply honestly with zero Swiggy writes.
13. As a shopper, I want `"clear cart"` to ask for a fresh inline Telegram confirmation button tap before emptying my cart, so that one typo never wipes everything.
14. As a shopper, I want typing `"yes"` in chat to never clear my cart, and I want expired, replayed, wrong-sender, or stale-connection confirmation taps to be rejected safely.
15. As a shopper, I want clearing an already-empty cart to reply `"Your Swiggy cart is empty."` without issuing a redundant write.
16. As a shopper, I want any failed write, timeout, malformed response, or failed post-write cart read to be reported honestly as an **Uncertain Write** (telling me to check my cart), never retried blindly and never claimed as done.
17. As a shopper, I want Swiggy rate limits (`429` or `-32000`) and expired/revoked connections to follow the existing rate-limit and refresh-first-then-reconnect flows without leaving blind retries behind.
18. As a shopper, I want multi-item cart requests (like `"add milk and bread"`), exact `"set to N"` edits, checkout/place-order/reorder requests, and address/account changes to stay safely refused or clarified until later phases.
19. As a shopper, I want delivery address selection reused whenever Swiggy's cart-write schema accepts or requires an address identifier, and I want address/store mismatches explained honestly without ever auto-clearing my cart.
20. As a shopper, I want **Chat Help**, **Unsupported Read**, and **Blocked Write** replies to accurately state what Grocer supports now (product lookup, cart/bill check, add/remove one item, clear cart with button tap) and what stays disabled (orders, tracking, support, multi-item edits, checkout).
21. As a pilot operator, I want the temporary read-only capability probe removed before closing Phase 4 so no extra diagnostic route stays deployed.
22. As a pilot operator, I want zero new dependencies, zero database schema changes, paced bulk language-model evaluations (`>= 25s` apart), and live checkout kept strictly locked off (`LIVE_CHECKOUT_ENABLED=false`).
23. As a pilot operator, I want separate explicit approval before each live Swiggy write slice (add one item, remove one item, clear cart), with dated redacted real vs. synthetic proof recorded in `STATUS.md`.

## Implementation Decisions

- **Strict separation of read vs. write capabilities:** Keep the Swiggy client's read-only allowlist strictly limited to `get_addresses`, `search_products`, and `get_cart`. Expose cart-write calls (`update_cart`, `clear_cart`) only through explicit write methods guarded against read-only call paths, keeping all other write tools (checkout, orders, addresses) rejected.
- **Read-only capability probe (temporary, removed before close):** Follow the established Phase 3 pattern — constant-time secret check, disabled when hosted mode is off, zero account writes. Inspect advertised `update_cart` and `clear_cart` input schemas and run one read-only `search_products` call to record only redacted field names, primitive types, and list lengths (never values, names, prices, IDs, addresses, or tokens). Lock exact write payload mapping only after recording the real redacted shapes.
- **Interpretation contract (v1 kept minimal):** Extend the strict JSON schema in the single-turn conversation boundary with:
  - `cart_add`: `query` required (normalized product name), `quantity` optional positive integer (or `null`, defaulting to `1`), `prompt` null.
  - `cart_remove`: `query` required (item name in cart), `quantity` optional positive integer (or `null` meaning remove entire line), `prompt` null.
  - `cart_clear`: `query`, `quantity`, and `prompt` all null.
  - Reject extra fields, tool calls, invalid/fractional/non-positive quantities, and keep `"set X to N"` and multi-item requests out of write intents (route to **Clarification** or **Blocked Write**). Keep checkout, order placement, reorder, and account edits as **Blocked Write**; orders, tracking, and support as **Unsupported Read**.
  - Wait for strict existing schema validation: existing intents (`search`, `cart_lookup`, `clarify`, `write_blocked`, `not_yet_supported`, `chat_help`) must accept `quantity: null` cleanly.
- **Read-before-write & read-after-write safety:**
  - Every **Cart Change** reads fresh `get_cart` immediately before calling `update_cart`. If any existing item in the cart lacks required write identifiers or has invalid quantity, refuse to write rather than silently dropping it.
  - Enforce Swiggy's `maxQuantity` when present (checking `existing_qty + add_qty` for adds); refuse honestly if exceeded.
  - If removing the last remaining item in the cart, follow Swiggy's verified contract from ticket 01 (e.g., empty list in `update_cart` if supported; otherwise do not invent behavior — confirm before implementing live).
  - Never retry `update_cart` or `clear_cart` automatically on timeout, network error, rate limit, or server error.
  - After a successful write response, always call fresh `get_cart` and display a short grounded action header followed by the existing verified bill formatter verbatim. If the write or post-write `get_cart` fails/errors/returns malformed data, return an **Uncertain Write** reply telling the user to check their cart.
- **In-memory confirmation & choice buttons (no DB migration):**
  - Store short-lived, one-use, 10-minute-expiring button tokens in single-process memory (with daemon cleanup timer and connection-snapshot binding, matching existing address and disconnect token patterns).
  - Use dedicated callback prefixes distinct from `a_` and `d_`:
    - `ca_` for add-variant selection (up to 3 in-stock options: name, pack, price).
    - `cr_` for remove-item selection (up to 3 matching cart lines).
    - `cc_` for **Cart Clear** confirmation.
  - Acknowledge `ca_`, `cr_`, and `cc_` callback queries promptly and send the resulting grounded cart/bill reply as a normal Telegram message — never through the 200-character-truncated `a_` alert path.
  - Validate allowed Telegram sender, private chat, expiry, one-use consumption, and unchanged connection snapshot before executing any button-triggered write.
- **Address handling on writes:** Reuse existing default/only/inline-button address selection only if the verified `update_cart` schema accepts or requires an address ID. If Swiggy rejects a write due to an address/store mismatch, explain honestly and never auto-clear the cart.
- **Token refresh safety on writes:** Refresh an expired access token *before* dispatching a write, and handle a clear `401` / auth rejection before mutation safely without creating a blind retry loop after an uncertain write.
- **No new deps, no schema changes, no checkout:** Zero new packages, zero database migrations, `LIVE_CHECKOUT_ENABLED=false` stays enforced.

## Testing Decisions

- **Good tests assert external behavior only** — check returned Telegram replies, outbound Swiggy HTTP method/payload sequences, callback button prefixes/expiry/replay rejections, zero unintended writes, and **Uncertain Write** handling; do not mock project modules or assert internal prompt wording.
- **Highest seams (matching existing repository prior art):**
  - **Swiggy transport boundary** (fake HTTP transport): read-only helpers reject write tools; explicit write methods allow only `update_cart`/`clear_cart`, preserve 1.0s serial spacing, reject all other write tools, and never auto-retry on `429`, `-32000`, timeout, or HTTP `5xx`.
  - **Capability-check HTTP boundary** (TestClient + disposable PostgreSQL + fake Swiggy responses): secret rejection, disabled-mode rejection, zero write calls, and zero leakage of synthetic personal strings/numbers/IDs.
  - **Conversation interpretation boundary** (unit + fake Groq HTTP boundary): strict validation of `cart_add`, `cart_remove`, `cart_clear`, optional positive integer `quantity`, rejection of invalid/fractional/zero/negative quantities, multi-item safety, and zero checkout/order write leaks.
  - **End-to-end cart changes through shopping and Telegram webhook boundaries** (disposable local PostgreSQL + fake Swiggy and Groq HTTP boundaries):
    - Add: unambiguous auto-add preserving existing items, default qty `1`, increment existing line, multi-match shows up to 3 `ca_` buttons and tap adds exact variant, out-of-stock/no-match writes nothing, `maxQuantity` exceeded writes nothing, missing identifier on existing cart item refuses write, address reuse / store-mismatch refusal without auto-clear, full untruncated cart+bill reply, **Uncertain Write** on write failure or failed post-write read (zero blind retry).
    - Remove: single match removes whole line or decrements `N`, `N >= current` removes line, multi-match shows up to 3 `cr_` buttons and tap removes exact line, missing item / empty cart writes nothing, preserves remaining items, last-item removal follows verified contract, **Uncertain Write** handled honestly.
    - Clear: text `"clear cart"` or `"yes"` never calls `clear_cart`, empty cart replies empty with no button/write, non-empty cart sends `cc_` button, wrong sender / expired / replayed / stale-snapshot tap rejected, valid tap clears and re-reads empty cart, **Uncertain Write** handled honestly.
    - Expired/refresh-failed connections and rate limits return honest existing replies without blind retries.
  - **Bulk live eval & online write slices (separate approval required):** Extend the standalone Groq holdout script (`PACING_SECONDS = 25` unchanged) with synthetic `cart_add`, `cart_remove`, `cart_clear`, ambiguity, and invalid-quantity cases (0 order/checkout write leaks). Obtain separate approval before each real Swiggy write slice: add → remove → clear.

## Out of Scope

- Exact `"set X to N"` / `"change X to N"` intent (deferred; add/remove counts cover basic adjustments).
- Multi-item cart changes (e.g., `"add milk and bread"`) — Phase 5.
- Order history, delivery tracking, reorders, and support — Phase 5.
- Address editing/switching with automatic cart clear.
- Checkout, payment, and the ₹1,000 all-in budget gate — Phase 7 (`LIVE_CHECKOUT_ENABLED=false`).
- Short-term conversation memory and in-memory address caching (logged separately).
- Rotating previously exposed keys (tracked as an operator security action prior to live deployment/tests).

## Further Notes

- Domain vocabulary follows `GLOSSARY.md` (**Cart Change**, **Cart Clear**, **Uncertain Write**, **Cart Lookup**, **Product Lookup**, **Clarification**, **Blocked Write**, **Unsupported Read**, **Chat Help**, **Grounded Reply**).
- Phase 4 checklist lives in `phases/04-cart-changes.md`; dated commands and redacted synthetic vs. real proof go in `STATUS.md`.
- Note on existing code: `app/telegram_webhook.py` currently truncates `a_` callback replies over 200 characters; new `ca_`, `cr_`, and `cc_` callbacks bypass that branch and send normal messages.
