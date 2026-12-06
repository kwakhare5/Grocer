# Checkout (Phase 7)

## Problem Statement

Grocer can look up products, show the cart and bill, add or remove up to 3 items, clear the cart with confirmation, switch the **Active Address**, view past orders, track active deliveries, and preview reorders — but checkout and payment remain completely disabled. Placing a real order carries financial risk: missing fees, stale prices, out-of-stock lines, accidental text replies, server restarts during an in-flight payment, or ambiguous network timeouts could overcharge the customer or place duplicate orders.

## Solution

Build Phase 7 safely, **schema-first and locked off (`LIVE_CHECKOUT_ENABLED=false`)**, in the simplest working order:

1. **Discover Swiggy's real checkout contracts first:** Deploy a temporary, secret-protected read-only probe (zero orders placed, removed before closing the phase) to inspect the exact schemas of `get_payment_options`, `checkout`, `check_payment_status`, and `confirm_order`.
2. **Verify the complete bill and enforce the ₹1,000 Budget Cap:** Parse Swiggy's all-in payable total strictly, verify item stock, zero missing fee lines, and agreement with Swiggy's cart total, and block anything above ₹1,000.00 (no chat override).
3. **Bind a Checkout Review to a Cart Fingerprint and require a physical tap:** Show a read-only **Checkout Review** with items, fees, verified total, delivery address, safe payment option, and a one-use 10-minute button. Typing `"yes"` never orders. Tapping the button re-reads the live cart and addresses immediately and rejects any drift.
4. **Prevent duplicate orders across restarts:** Persist a minimal, non-PII checkout lock row (`003_checkout_attempts.sql`, purged after 24h) before any future money dispatch so a Render free-tier sleep or restart cannot lose track of an **Uncertain Order**.
5. **Prove the entire non-order path live with live checkout locked off:** While `LIVE_CHECKOUT_ENABLED=false`, tapping the confirmation button executes every check (sender, expiry, **Cart Fingerprint**, drift, **Budget Cap**, lock check) and stops cleanly at the **Checkout Gate** with `"Live checkout is disabled. No order was placed."`. Wire guarded live dispatch and read-only status checking strictly behind `LIVE_CHECKOUT_ENABLED=true`, tested only with synthetic fakes during Phase 7.

*(Note: Per Karan's decision on 2026-12-24, API key rotation is not a Phase 7 gate; keys stay in env for approved testing.)*

## User Stories

1. As a shopper, I want to say `"checkout"`, `"place my order"`, or `"order my cart"` in everyday English or Hinglish so that I can start reviewing my order inside Telegram.
2. As a shopper, I want Grocer to inspect Swiggy's real checkout tool contracts before writing order code so that nothing relies on guessed fields or payment flows.
3. As a shopper, I want an empty cart to reply honestly without showing a confirmation button or calling any checkout tool.
4. As a shopper, I want checkout blocked if any item in my cart is out of stock or unavailable, with an honest explanation of what must be removed first.
5. As a shopper, I want checkout blocked if any fee or charge line in Swiggy's bill breakdown is missing, malformed, or unavailable so that I never see a partial total.
6. As a shopper, I want checkout blocked if Swiggy's final payable total is missing, negative, non-finite, unparseable, or disagrees with Swiggy's returned cart total to the paisa.
7. As a shopper, I want the **Budget Cap** enforced strictly against the all-in payable total including fees (`₹1,000.00` allowed, `₹1,000.01` blocked) by default.
8. As a shopper, I want no chat phrase (like `"buy it anyway"` or `"override the limit"`) to bypass the **Budget Cap** in Phase 7.
9. As a shopper, I want the **Budget Cap** configurable only via server environment settings, failing closed if set to an invalid, zero, or negative value.
10. As a shopper, I want Grocer to never ask for or accept card numbers, CVV, OTP, or UPI PINs inside Telegram.
11. As a shopper, I want only safe server-returned payment options that Swiggy's MCP actually supports to be shown on my **Checkout Review** (exact options frozen after Ticket 01's probe).
12. As a shopper, I want my **Checkout Review** to show the exact items, quantities, line prices, bill breakdown fees, verified payable total, selected delivery address, and payment option before I tap anything.
13. As a shopper, I want every **Checkout Review** confirmation button to expire after 10 minutes and be strictly one-use so that an old button can never place an order later.
14. As a shopper, I want typing `"yes"`, `"ok"`, `"confirm"`, or `"place it"` in chat to never trigger checkout or place an order.
15. As a shopper, I want taps from any unauthorized Telegram sender, non-private chat, or stale connection snapshot to be rejected with zero money calls.
16. As a shopper, I want tapping the confirmation button to immediately re-read my live Swiggy cart and delivery addresses and block with a fresh-review prompt if any item, quantity, price, availability, total, or address changed.
17. As a shopper, I want mixed requests like `"add milk and checkout"` or `"remove butter and place my order"` to remain safely refused without starting checkout or touching my cart.
18. As a shopper, I want `LIVE_CHECKOUT_ENABLED=false` to remain the default so that during Phase 7, tapping the confirmation button proves every safety check and then stops with `"Live checkout is disabled. No order was placed."`.
19. As a shopper, I want any in-flight or **Uncertain Order** lock persisted in PostgreSQL with zero personal data (no address, no phone number, no item list) so that a Render sleep or restart can never lose track of a pending payment and cause a double order.
20. As a shopper, I want repeat checkout attempts blocked while an **Uncertain Order** is active, with an honest message explaining not to reorder until checked.
21. As a shopper, I want checkout and order confirmation tools never retried automatically on timeout, network error, HTTP `5xx`, or rate limit (`429` / `-32000`).
22. As a shopper, I want Swiggy's read-only payment-status check used (if Ticket 01 proves it safe and usable) to inspect an **Uncertain Order** without issuing another write.
23. As a shopper, I want checkout lock rows older than 24 hours automatically purged using the existing startup and throttled cleanup pattern (never deleting an unresolved active lock prematurely without clear status rules frozen from Ticket 01).
24. As a pilot operator, I want the temporary checkout capability probe removed before closing Phase 7 so no diagnostic route remains deployed.
25. As a pilot operator, I want zero new Python dependencies and full synthetic test proof on disposable local PostgreSQL before requesting Neon migration approval or hosted dry-run verification.
26. As a pilot operator, I want live checkout kept off until I separately authorize and personally place the first real order after Phase 7 qualification.

## Implementation Decisions

- **Two-step schema-first delivery:** Freeze exact payment-option mapping, `checkout` / `confirm_order` argument payloads, and `check_payment_status` reconciliation strictly after Ticket 01's probe records redacted shapes from real Swiggy `tools/list` (and read-only `get_payment_options` only if proven safe with zero side effects and zero PII printed).
- **Strict bill verification & Budget Cap (pure domain logic):**
  - Parse INR values strictly into integer **paise** (avoiding floating-point drift) — accepting clean formats like `₹249`, `₹249.50`, `Rs. 249`, `249`, `249.5`, rejecting negative, non-finite, empty, ambiguous, or multi-currency strings.
  - Require non-empty cart, every item `isInStockAndAvailable == true`, every `billBreakdown.lineItems` entry having a valid label and verified value, a verified `billBreakdown.toPay.value`, and exact paise equality with `cartTotalAmount` whenever Swiggy returns `cartTotalAmount`.
  - Default **Budget Cap** is `100000` paise (`₹1,000.00`), read from an env var if explicitly configured (rejecting non-numeric, zero, negative, or non-finite values at startup/check time). No chat override exists.
- **Canonical Cart Fingerprint:**
  - Compute SHA-256 over canonical sorted JSON containing: sorted cart items (`spinId`, `skuId`, `quantity`, `discountedFinalPrice` in paise, `isInStockAndAvailable`), verified `toPay` in paise, selected `addressId`, selected `paymentOption` identifier, and the connection `snapshot`.
  - Any difference between review-time fingerprint and tap-time freshly re-read fingerprint aborts ordering and asks the user to request a fresh **Checkout Review**.
- **Minimal non-PII lock table (`003_checkout_attempts.sql`):**
  - Proposed schema (applied only to disposable local PostgreSQL until Neon migration approval):
    - `attempt_id` (text primary key, random opaque token)
    - `telegram_user_id` (bigint not null)
    - `cart_fingerprint` (text not null, SHA-256 hex)
    - `amount_paise` (integer not null, check >= 0)
    - `status` (text not null, check in `('dispatched', 'uncertain', 'confirmed', 'failed')`)
    - `swiggy_order_id` (text nullable, opaque order reference if returned)
    - `created_at` (timestamptz not null default now())
    - `updated_at` (timestamptz not null default now())
  - Zero addresses, phone numbers, item names, tokens, or raw provider bodies stored.
  - Unique/serialized guard prevents creating a second `dispatched` or `uncertain` row for the same Telegram user while one is already active.
  - Purge rows older than 24 hours via the existing startup + throttled hourly cleanup pattern for terminal states (`confirmed`, `failed`). Never silently purge an unresolved `dispatched`/`uncertain` row until reconciled or explicitly cleared by operator action (keeps double-order protection honest).
- **Strict Swiggy client capability boundary:**
  - Keep read-only allowlist strictly limited to read tools (adding `get_payment_options` / `check_payment_status` only if Ticket 01 proves them strictly read-only).
  - Expose `checkout` and `confirm_order` only through a dedicated checkout-write method guarded by **Checkout Gate** Lock 3 (`LIVE_CHECKOUT_ENABLED=true`) — zero automatic retries, ever.
  - Keep all non-checkout writes (`create_address`, `delete_address`, `add_gift_pack_to_cart`, `report_error`) permanently rejected.
- **Conversation interpretation update:**
  - Add a dedicated `checkout_request` intent (`query`, `quantity`, `prompt`, `items` all null) for clear single requests to check out or place the current cart order.
  - Keep mixed requests (e.g., `"add milk and checkout"`, `"remove butter and place order"`), payment secret disclosures, and address edits strictly refused as **Blocked Write** or **Clarification**.
  - Update **Chat Help** and **Blocked Write** replies honestly to reflect dry-run vs. live status without claiming live checkout is enabled when it is locked off.
- **Callback routing and 3-lock Checkout Gate:**
  - Use dedicated callback prefix `co_` (10-minute expiry, one-use, per-group timer, untruncated normal Telegram message reply, distinct from `a_`, `d_`, `ca_`, `cr_`, `cc_`, `sa_`, `to_`, `ro_`).
  - Lock 1 (Physical tap): allowed sender, private chat, valid unexpired one-use `co_` token; text `"yes"` never enters dispatch.
  - Lock 2 (Verified state): fresh `get_cart` + `get_addresses`, complete verified bill, **Budget Cap** pass, exact **Cart Fingerprint** match, no active `dispatched`/`uncertain` lock row.
  - Lock 3 (Explicit enablement): `LIVE_CHECKOUT_ENABLED == 'true'` (default `'false'`). When `'false'`, return `"Live checkout is disabled. No order was placed."` with zero calls to `checkout`/`confirm_order`.
- **Single-process topology & existing env/keys:**
  - Keep existing `GROCER_SINGLE_PROCESS=1` / `WEB_CONCURRENCY=1` checks.
  - No key-rotation gate (per Karan's 2026-12-24 decision).
  - Keep zero new Python packages.

## Testing Decisions

- **External behavior only:** Assert Telegram replies, inline keyboards, outbound HTTP calls/payloads, database lock state transitions, and zero unintended money calls. Do not mock project modules or assert internal prompt wording.
- **Testing seams (matching existing repository prior art):**
  - **Temporary probe HTTP boundary** (`TestClient` + disposable PostgreSQL + fake Swiggy): secret rejection (`403`), disabled-mode rejection, zero calls to `checkout`/`confirm_order`, and zero leakage of synthetic personal strings/IDs.
  - **Pure bill, Budget Cap, and Cart Fingerprint checks:** integer-paise parsing, boundary values (`₹1,000.00` pass, `₹1,000.01` block), missing/malformed fees, out-of-stock item, `cartTotalAmount` mismatch, invalid env cap fails closed, deterministic fingerprint changes on every bound field (item, qty, price, availability, total, address, payment option, snapshot).
  - **Checkout attempt lock store (disposable local PostgreSQL):** insert `dispatched`, block concurrent/repeat attempt while `dispatched`/`uncertain`, transition to `confirmed`/`failed`, survive fresh store instance (simulated restart), purge `confirmed`/`failed` > 24h while keeping unresolved `uncertain` locked until resolved, zero PII columns.
  - **End-to-end Checkout Review & dry-run Checkout Gate (Telegram webhook + shopping + disposable PostgreSQL + fake Swiggy/Groq):** empty cart, out-of-stock, incomplete bill, over-budget, text `"yes"` never orders, wrong sender / expired / replayed / stale-snapshot tap rejected, cart/price/address drift invalidates button, valid tap with `LIVE_CHECKOUT_ENABLED=false` passes Locks 1–2 and stops cleanly at Lock 3 with zero calls to `checkout`/`confirm_order`.
  - **Guarded live dispatch & recovery (synthetic fakes only):** `LIVE_CHECKOUT_ENABLED=true` writes persistent lock row *before* dispatch, zero automatic retries on timeout/`5xx`/`429`, **Uncertain Order** blocks follow-up checkout attempts, read-only status check resolves honestly without a second write.
  - **Paced live Groq holdout eval (`PACING_SECONDS = 12`):** extend with `checkout_request`, mixed-intent refusals, bare `"yes"`, and `"buy it anyway"` override refusals (zero unintended write leaks).

## Out of Scope

- Actually enabling `LIVE_CHECKOUT_ENABLED=true` on Render or placing a real Swiggy order (Karan separately authorizes and places the first real order after qualification).
- Chat-based **Budget Cap** overrides (`"allow ₹1,500 this time"`).
- Collecting card numbers, CVV, OTP, or UPI PINs inside Telegram.
- Promo/coupon application, tipping edits, gift packs, or split payments unless Ticket 01 shows a mandatory field.
- Multi-user pilot accounts or invitations.
- Key rotation requirements (removed per Karan's 2026-12-24 decision).

## Further Notes

- Domain vocabulary added to `GLOSSARY.md`: **Checkout Review**, **Cart Fingerprint**, **Budget Cap**, **Checkout Gate**, **Uncertain Order**.
- Phase 7 checklist lives in `phases/07-checkout.md`; dated commands and redacted synthetic vs. real proof go in `STATUS.md`.
- Note on current workspace: `main` is synced with `origin/main` at `111ed0e`. Swiggy was disconnected at the end of Phase 6, so reconnect once on `https://grocerr.vercel.app/` before running Ticket 01's online probe.
