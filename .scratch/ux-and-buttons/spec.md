# UX, Formatting, and Quick-Action Buttons

**Status:** ready-for-agent

## Problem Statement

Grocer works end-to-end in Telegram, but real usage and code review surfaced several friction points:

- Two list headers miss their emoji icons and bold styling (active delivery address picker and recent order history).
- **Checkout Review** crowds totals, delivery address, payment note, and **Budget Cap** check together without a divider, and uses developer-facing payment wording.
- Missing bill breakdowns and ETAs print repeated `"not returned by Swiggy."` lines; delivery tracking stacks a double header when falling back to the latest order.
- **Chat Help**, **Blocked Write**, and **Unsupported Read** replies each repeat the same 45-word feature essay.
- Product search, **Cart Lookup**, post-change cart replies, and start/help replies have no quick-action buttons, forcing customers to type follow-up commands.
- Confirmation prompts (disconnect, **Cart Clear**, **Checkout Review**) lack a `Cancel` button, and expired buttons give vague dead-end messages instead of a 1-line retry hint.
- Long item and address names are hard-sliced at 60 characters on buttons, cutting off pack sizes, prices, and address details — with no full numbered list in the message text above ambiguous add/remove pickers.
- Cart adds can end up with 4–5 units silently (high quantity cap with no confirmation for ≥ 4 units, pack-size misreads, and silent stacking onto existing cart quantities) and bypass the 5-minute address cache.

## Solution

Tighten every customer-facing reply so it is short, scannable on a phone, and plain-English — keeping every essential fact (name, pack size, price, fees, total, delivery address, **Budget Cap**, and safety warnings) intact. Put full details in numbered message text with short clean buttons below, add compact quick-action buttons and universal `Cancel` buttons to cut typing, reuse the address cache on adds, and add a confirmation guard for ≥ 4 units.

## User Stories

1. As a Telegram shopper, I want every list header (cart, orders, delivery status, addresses, **Checkout Review**) to show its matching icon and bold title so I can scan replies instantly.
2. As a Telegram shopper, I want **Checkout Review** to separate items, bill totals, and address/payment/limit details with clean dividers so I can verify the order at a glance.
3. As a Telegram shopper, I want plain-English copy for payment status (`Chosen at real checkout (no card/OTP)`) and **Active Address** confirmation (without jarring `"server restarts"` wording) while still being honest about session behavior.
4. As a Telegram shopper, I want missing bill details or ETAs to appear as one short honest line (`Bill not available from Swiggy.` / `ETA not available yet.`) rather than repeated boilerplate lines.
5. As a Telegram shopper, I want delivery tracking to show a single clean header when falling back to my latest order instead of stacking two headers.
6. As a Telegram shopper, I want **Chat Help**, **Blocked Write**, and **Unsupported Read** replies to be 1–2 short lines specific to my message, paired with `Cart`, `Addresses`, and `Orders` buttons instead of repeated 45-word essays.
7. As a Telegram shopper, I want missing 1-word shortcuts (`checkout`, `menu`, `start`) added alongside existing shortcuts (`cart`, `orders`, `address`, `addresses`, `help`, `track`) to skip the language model and answer immediately (privacy checks still run first).
8. As a Telegram shopper, I want expired buttons to give a clear 1-line hint telling me what short word to send (`cart`, `checkout`, `address`, or my search) instead of a vague dead end.
9. As a Telegram shopper, I want a `Cancel` button right beside the confirm button on disconnect, **Cart Clear**, and **Checkout Review** so I always have an obvious safe exit.
10. As a Telegram shopper, I want `Cart`, `Addresses`, and `Orders` starter buttons after connecting Swiggy and on help/blocked/unsupported replies so I do not have to memorize commands.
11. As a Telegram shopper, I want a **Product Lookup** reply to show 1 best match with `Add 1`, `More options`, and `Cart` buttons so I can act without typing another message.
12. As a Telegram shopper, I want tapping `More options` to show up to 3 alternatives from the **same** Swiggy search result (zero extra Swiggy API calls), with the full numbered list in text and short buttons below (`1. Amul Taaza · ₹38`).
13. As a Telegram shopper, I want **every** picker (ambiguous add, ambiguous remove, **More options**, addresses, multi-order tracking) to show the full numbered list in the message text and short clean buttons below so long names, pack sizes, and prices are never cut off.
14. As a Telegram shopper, I want adding **4 or more units** in one go (or stacking total cart quantity past 4) to require a quick confirmation button (`Add <qty>` / `Cancel`), and the language model prompt to never infer quantity from pack size (`"500ml"`, `"pack of 4"`).
15. As a Telegram shopper, I want `add` to reuse the 5-minute address cache for faster replies and clearly note when an item stacks onto an existing cart quantity (e.g., `now 2 in cart`).
16. As a Telegram shopper, I want **Cart Lookup** and post-add/post-remove replies with 1–3 items to show `−1`, `+1`, and `Remove` buttons per item plus `Review checkout` and `Clear cart` so I can adjust my basket and review checkout in taps.
17. As a Telegram shopper, I want **Cart Lookup** and post-change replies with 4 or more items to show only `Review checkout`, `Clear cart`, and a 1-line edit hint so the chat stays uncluttered.
18. As a safety-conscious pilot owner, I want every new button and guard to preserve existing invariants: no auto-writes on expired/replayed/wrong-sender taps, read-before-write and **Uncertain Write** handling on cart edits, Swiggy as source of truth, and `LIVE_CHECKOUT_ENABLED=false` strictly enforced.

## Implementation Decisions

- **Formatting and copy:** Fix HTML header matching and add a divider before delivery address details in **Checkout Review** inside the webhook formatting layer; shorten order history, missing-bill, missing-ETA, tracking fallback, address picker/confirm, payment label, and help/blocked/unsupported copy across the result formatter, shopping coordinator, read-only actions, and checkout actions.
- **Shared error tuple:** Consolidate the repeated read-error tuple into the shared shopping session module.
- **Shortcuts and expiry:** Add the missing exact whole-message shortcuts (`checkout`, `menu`, `start`) in the conversation shortcut table (keeping phone/email privacy blocking first and preserving all existing shortcuts). Return context-specific 1-line retry hints for expired callback keys.
- **Cancel and navigation callbacks:** Introduce `cx_` (cancel pending disconnect, **Cart Clear**, **Checkout Review**, or large-quantity add confirmation without touching Swiggy) and `nav_` (route `Cart`, `Addresses`, `Orders` directly without calling Groq) in the webhook transport.
- **Numbered text lists + short buttons:** Render the full name, pack size, and price (or full address label) as a numbered list in message text for every picker (add, remove, **More options**, addresses, active orders), with short numbered button labels below that never truncate pack size or price.
- **Quantity guard & address cache:** Tighten the language model prompt so pack sizes/multipack titles are never misread as order quantity (default `null` → 1 unless explicitly requested). Require an inline confirmation tap (`Add <qty>` / `Cancel`) when adding ≥ 4 units or when stacking total quantity past 4. Reuse the existing 5-minute address cache in cart add flows and include a `now N in cart` note when stacking onto an existing line.
- **Search and cart buttons:** Reuse the existing single-item candidate cache for `More options` (0 extra Swiggy calls, up to 3 alternatives) and reuse existing single-item add/remove, **Cart Clear**, and **Checkout Review** paths for cart action buttons. Show per-item `−1`/`+1`/`Remove` rows for 1–3 items and summary buttons + 1-line edit hint for 4+ items.
- **No schema or dependency changes:** All new button payloads remain strictly in process memory with existing 10-minute expiry timers and disconnect/reconnect clearing.

## Testing Decisions

- **High seam preference:** Test behavior through the public webhook and shopping coordinator interfaces (plus the conversation shortcut matcher) using disposable local PostgreSQL and synthetic Swiggy boundary fakes — never mock project modules or call live services in automated tests.
- **Coverage:** Verify HTML header icons and dividers, collapsed missing-bill/ETA copy, single-header tracking fallback, new shortcuts (and PII blocking precedence), expired-button retry hints, `Cancel` button safety (normal, replay, wrong sender, zero writes), `nav_` buttons, full numbered lists + short buttons on every picker, ≥ 4 unit confirmation (direct and stacked), stacked `now N in cart` note, address-cache reuse on add, `More options` (zero extra Swiggy calls), cart buttons for 1–3 items vs 4+ items, and post-add/post-remove follow-up buttons.
- **Prior art:** Extend existing conversation, fast-path, HTML formatting, cart, checkout review, address, order history, and tracking test modules.

## Out of Scope

- Enabling live checkout or placing a real order.
- New dependencies, database migrations, CI workflows, or multi-user support.
- Changing Swiggy MCP read-only/write allowlists or safety locks.
- Observing real past-order/tracking shapes (deferred until a real Swiggy order exists) or reconnecting Render's GitHub auto-deploy hook (dashboard action).

## Further Notes

- Run targeted tests + Ruff after each ticket, then the full local test suite + Ruff against disposable PostgreSQL once all 4 tickets finish.
- Record dated, redacted proof in `STATUS.md`.
