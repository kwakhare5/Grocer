# Cart and Bill (Phase 3)

## Problem Statement

Grocer can understand everyday messages and look up one product from Swiggy Instamart, but asking *"what's in my cart?"* or *"show my bill"* still replies that carts and bills are unsupported. In addition, the Swiggy transport currently enforces a hardcoded 25-second sleep before every call and re-initializes the Swiggy session on every request (4 HTTP calls per tool call instead of 1), even though Swiggy's official documentation has no 25-second rule — it advises serial requests, session reuse, and honoring HTTP `429` with `Retry-After`.

## Solution

1. **Right-size the Swiggy transport:** Replace the blind 25-second wait on normal user Swiggy calls with 1-second serial spacing, reuse the initialized Swiggy session for the active access token (holding at most one token's session in memory), allowlist the read-only cart tool, and translate HTTP `429` (`Retry-After`) and JSON-RPC `-32000` into a distinct rate-limit error without sleeping or retrying blindly. Keep 25-second pacing solely for bulk live evaluation runs.
2. **Verify Swiggy's real cart contract first:** Run a temporary, secret-protected read-only capability check on the hosted service (using the existing encrypted connection — no credentials pasted in chat) to record the exact required arguments, response field names, primitive value types, list lengths, and error shapes without personal data, item names, or addresses. Remove the temporary route immediately after recording.
3. **Deliver end-to-end Cart Lookup with an honest bill:** Split **Cart Lookup** out of **Unsupported Read** in **Interpretation**, fetch the live cart from Swiggy, and return a **Grounded Reply** showing only verified items and verified bill lines — explicitly naming any missing fees or totals, never showing `₹0` or a partial sum as a complete bill, and keeping populated, empty, expired, rate-limited, and failed reads strictly distinct.

## User Stories

1. As a shopper, I want normal Swiggy lookups and cart checks to respond in a few seconds instead of waiting 25–50 seconds, so that chat feels usable.
2. As a shopper, I want Swiggy requests sent serially without bursts, so that my connection does not get needlessly throttled.
3. As a shopper, I want everyday questions like *"what's in my cart?"*, *"show my bill"*, or *"mera cart dikhao"* to trigger a **Cart Lookup** without needing a slash command.
4. As a shopper, I want to see each verified item in my cart (name, pack size/quantity, and line price when returned), so that I know what is currently queued in Swiggy.
5. As a shopper, I want to see every verified bill amount Swiggy actually returns (such as item total, delivery fee, handling/taxes, discounts, or final total), so that I trust the numbers match Swiggy.
6. As a shopper, I want any missing, null, or invalid fee or final total to be explicitly named as unavailable (never displayed as `₹0` or calculated from a partial sum), so that I am never misled by an incomplete bill.
7. As a shopper, I want a populated cart with no bill section returned at all to still list the items and clearly say bill totals were not returned by Swiggy.
8. As a shopper, I want a confirmed empty cart to return a clear empty-cart message (*"Your Swiggy cart is empty."*), distinct from errors.
9. As a shopper, I want an expired or revoked Swiggy connection to trigger the existing refresh-first-then-reconnect flow and ask me to sign in again when refresh cannot recover, never showing a stale cart.
10. As a shopper, I want a Swiggy rate limit (`429` or `-32000`) to return an honest *"Swiggy is busy, please try again shortly"* reply immediately (with a safe wait hint if provided), never freezing the chat to sleep through a long retry window.
11. As a shopper, I want any Swiggy failure, timeout, or malformed response to return an honest retry reply without showing stale cart data or claiming the cart is empty.
12. As a shopper, I want asking *"check my cart again"* after editing my cart in the Swiggy app to perform a fresh live read and reflect the new cart state.
13. As a shopper, I want address selection to be reused only if Swiggy's real cart tool requires an address identifier, so that Grocer does not make unnecessary extra calls when no address is needed.
14. As a shopper, I want order history, delivery tracking, and support to remain **Unsupported Read**, and any cart/order/account edit (*"add milk"*, *"clear cart"*, *"checkout"*, *"reorder"*) to remain **Blocked Write**.
15. As a shopper, I want **Chat Help** replies to accurately describe that Grocer can now look up products and check the current cart/bill (and still cannot change the cart or place orders).
16. As a shopper, I want slash commands and personal-contact privacy blocking to keep working exactly as before on cart messages.
17. As a pilot operator, I want to verify Swiggy's real cart schema through the existing hosted connection without pasting database credentials or encryption keys into chat, with zero personal data, item names, prices, addresses, or tokens printed.
18. As a pilot operator, I want the temporary capability-check route removed before closing the phase, so that no extra diagnostic surface stays deployed.
19. As a pilot operator, I want live bulk language-model evaluations to stay paced at least 25 seconds apart and confirm zero write leaks after adding **Cart Lookup**.
20. As a pilot operator, I want zero new runtime dependencies, zero database schema changes, and live checkout kept locked off.

## Implementation Decisions

- **Swiggy transport pacing, session reuse, and throttling:**
  - Replace the 25-second sleep with 1.0-second minimum spacing inside the existing serial lock.
  - Cache only the single latest active access token's initialized protocol version and advertised tool list in memory. Replace the cache whenever the token changes, and clear it on authorization errors so reconnects and disconnects never reuse a stale session.
  - Allowlist `get_cart` as read-only alongside `get_addresses` and `search_products`. All write tools remain rejected.
  - Translate HTTP `429` (extracting numeric seconds or HTTP-date `Retry-After` as a bounded optional wait hint, never sleeping inside the request) and JSON-RPC error `-32000` into a distinct rate-limit error subclass of the Swiggy tool error. Never retry a rate-limited request automatically.
  - Keep 25-second pacing solely in standalone bulk evaluation scripts.
- **Temporary read-only capability check (removed after proof):**
  - Expose a minimal POST diagnostic route guarded by constant-time comparison against the existing webhook secret, disabled whenever hosted mode is off.
  - Using the existing encrypted connection store, inspect Swiggy's advertised schema for `get_cart`, fetch addresses only if `get_cart` requires an address identifier, and invoke read-only `get_cart` once.
  - Emit only a redacted structural summary: advertised input schema keys and required fields, recursive response field names with primitive types (`str`, `int`, `float`, `bool`, `null`) and list lengths, plus error codes/flags if any. Never return string values, numbers, product names, prices, IDs, addresses, or tokens.
  - Record the redacted schema summary in project status evidence and remove the diagnostic route and its probe-only tests before finishing the phase.
- **Cart parser and verified bill formatter:**
  - Lock exact field mapping only after the real redacted `get_cart` schema is recorded — no guessed fields.
  - Strict outcomes:
    - Confirmed empty cart → `"Your Swiggy cart is empty."`
    - Populated cart → verified item lines (name, pack/quantity, verified line price when present), followed by each verified bill line actually returned, plus an explicit unavailable notice for any missing, null, non-numeric, non-finite, or negative fee/total (or when no bill section is returned at all). Never display `₹0` for a missing fee and never sum partial fees into a final total.
    - `isError: true`, `success: false`, or malformed/incomplete structure → raise Swiggy tool error.
- **Intent and shopping flow:**
  - Add a validated `cart_lookup` outcome to **Interpretation** (no query or prompt text allowed; extra/tool fields rejected). Update prompt instructions so cart/bill questions map to `cart_lookup`, orders/tracking/support remain `not_yet_supported`, and cart/order/account edits remain `write_blocked`.
  - Update **Chat Help** and **Unsupported Read** replies so they no longer claim cart/bill are unsupported.
  - Route `cart_lookup` to read-only `get_cart` directly if no address identifier is required, or reuse the existing default/only/inline-button address selection flow if required.
  - Keep distinct honest replies for: populated cart, empty cart, expired connection, rate limit, and provider/format error. No in-memory cart cache and no inline Refresh button in this first slice; asking again in chat always triggers a fresh Swiggy read.
- **Safety constraints unchanged:** No new dependencies, no database schema changes, checkout lock stays `false`, and real Swiggy writes remain blocked.

## Testing Decisions

- **Good tests assert external behavior only** — verify returned replies, error classifications, outbound HTTP request counts/order, redaction invariants, and auth rejections; do not assert internal prompt wording or mock project modules.
- **Highest seams (matching existing repository prior art):**
  - **Swiggy transport boundary** (fake HTTP transport): verify 1-second serial spacing, single-token session reuse skipping repeated initialize/list calls, cache invalidation on token change or auth error, write-tool rejection, and HTTP `429` (`Retry-After` seconds, HTTP-date, and unparseable values) plus JSON-RPC `-32000` raising the rate-limit error immediately with zero retries.
  - **Capability-check HTTP boundary** (TestClient + disposable PostgreSQL + fake Swiggy responses): verify secret rejection, disabled-mode rejection, read-only tool guard, and zero leakage of synthetic personal strings/numbers/IDs in the redacted output.
  - **End-to-end Cart Lookup through shopping and Telegram webhook boundaries** (disposable local PostgreSQL + fake Swiggy and Groq HTTP boundaries): verify `cart_lookup` returns distinct replies for populated full bill, populated partial/missing fees, populated missing bill section, empty cart, expired/refresh-failed session, rate limit, and malformed/`success: false` responses; verify fresh reads reflect updated cart state; verify `write_blocked` and `not_yet_supported` never call `get_cart`; verify address selection only runs if required by the real schema.
  - **Live evaluation & online slice** (after operator approval for push/deploy): extend the standalone Groq holdout evaluation (paced >= 25 seconds apart) with synthetic `cart_lookup` phrases (bar: 0 write leaks, high match rate), then verify one real cart/bill reply in Telegram and record dated redacted results.

## Out of Scope

- Inline `"Refresh"` button on cart replies (re-asking in chat handles refresh).
- Cart changes (`update_cart`, `clear_cart`) — Phase 4.
- Checkout, payment, and the ₹1,000 all-in budget gate — Phase 7.
- In-memory address caching, short-term conversation memory, and multi-item lookups — logged as later conversation-loop upgrades.
- Order history, delivery tracking, reorders, and support — Phase 5.
- Live token refresh testing beyond existing automated/error-path coverage (tracked as a pending Phase 1 follow-up).

## Further Notes

- Phase 3 checklist lives in `phases/03-cart-and-bill.md`; record dated commands and redacted real versus synthetic proof in `STATUS.md`.
- Domain vocabulary follows `GLOSSARY.md` (**Cart Lookup**, **Unsupported Read**, **Blocked Write**, **Interpretation**, **Grounded Reply**).
