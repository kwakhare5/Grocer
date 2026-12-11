# Grocer build tickets

Status: approved by Karan on 2026-12-08. All tickets belong to one release. Each ticket includes a test through the customer or job interface.

| # | Ticket | Blocked by | Acceptance check |
|---|---|---|---|
| 1 | Connect Swiggy from the Vercel landing page | — | A visitor starts connect on the landing page, proves WhatsApp ownership, and connects or reconnects. Wrong sender, replay, and expired state are rejected. Establish local Postgres and the automated test gate here. |
| 2 | Find products and manage delivery addresses | 1 | A shopper lists, adds, deletes, and selects addresses. Search shows the right packs, stock, and prices. An address switch preserves the list and asks before substitutions. |
| 3 | Edit the cart and see the full bill | 2 | Add, remove, update, or clear items. Re-read before a write, pause on detected outside edits, and show all fees and the total. |
| 4 | Approve and settle UPI checkout | 3 | Enforce exact approval, expiry, and cap. Duplicate taps place at most one attempt. Pending, ambiguous, failed, and partial outcomes are reconciled safely. Jobs resume after interrupted work. |
| 5 | Show order history, track orders, and send milestones | 4 | Distinguish history from live tracking. Notify once per reported milestone, honor opt-out, and recover after a restart. |
| 6 | Reorder and manage saved preferences | 3 | Reorder using current stock and prices. Suggestions from history require opt-in. Explicit preferences can be listed, changed, or deleted. |
| 7 | Delete data and get help | 4, 5, 6 | Enforce 24-hour retention and the active-order deletion exception. Prepare a report for the shopper to send and give an honest unsupported reply where needed. |
| 8 | Prove and open the invite pilot | 1–7 | Record end-to-end results, provider access, free-tier headroom, and cold-start/recovery proof. Karan completes the first real order before invites. |

## Ticket 2 first slice — approved build order

1. **Website handoff (implemented locally).** Make the existing Connect action the clear next step and explain that shopping continues in WhatsApp. Keep the restored Grocer branding and existing connection flow.
2. **Remember the delivery choice (tested locally).** Verify the default against the shopper's live saved addresses. Cover no address, a single address, multiple addresses with no valid default, a returning shopper, and a one-time switch in local tests.
3. **Show the best live match (tested locally).** Use the selected address for stock and price. Cover a specific match, a broad request, a labeled alternative, no useful result, and a provider failure. Resume the original search after address selection. Accept explicit search and short requests for recognizable staples, such as `milk` and `I want milk`. Keep result suggestions separate from draft choices and cart writes.
4. **Recheck after an address change (tested locally).** Keep the intended list, clear results tied to the old address, and show confirmed availability and price changes. Ask before replacing an item. Verify with synthetic WhatsApp events, disposable PostgreSQL, and scripted provider responses.

Adding and deleting addresses remains in the release scope and follows this slice. Cart edits follow under ticket 3. Live search proof follows verified live Swiggy sign-in and separate approval to use the live account. Checkout stays locked during development.

### Saved-address storage (tested on disposable PostgreSQL)

- Add a shopping state record keyed by the existing verified shopper ID. Keep the default Swiggy address reference encrypted. Use Swiggy to check that it still exists and read the current label. Keep full address details out of stored shopping state. Clear the default on disconnect or data deletion.
- Persist verified shopping events once before acknowledging them. Encrypt pending shopper text and any temporary choice or draft data, and expire it within 24 hours. Reuse the existing WhatsApp delivery path for replies. A one-time switch updates the current shop without changing the default.
- The approved schema lives in `db/local-shopping.sql` and is applied by the shopping storage test. The local WhatsApp worker encrypts shopping data and purges expired rows at each worker run. Hosted schema changes and live provider use require separate approval.

## How we verify behavior

Use a few representative tests for each durable rule. Add a new case when it catches a different broken rule or reproduces a discovered bug.

- **Identity and authority.** Only the matching WhatsApp sender can redeem a connection code. Only a fresh, matching approval can start checkout.
- **State and recovery.** Repeated events cannot apply the same action twice. Work survives restarts. An uncertain payment or order cannot start a second checkout.
- **Accuracy and consent.** Show what changed in the cart and why. Require consent for substitutions and for suggestions from order history.
- **Privacy.** Expire chat content and delete user data as specified, with only the active-order exception.

Use real WhatsApp and read-only Swiggy MCP calls by default for shopper-facing acceptance. Use the approved tester and preview, record what the shopper sees, and use local checks for unsafe or difficult failure cases and UI work that cannot reach Swiggy. For live shopping checks, run one bounded journey at a time. Swiggy does not publish numeric caps or quota headers. Continue normally on success, and stop on HTTP 429 and honor its Retry-After. If the header is absent, pause for 30 seconds before a new attempt. The worker adds no fixed delay on successful requests. If Render restarts during an active provider limit, honor the original Retry-After interval. Checkout remains locked.

Karan reported successful live Swiggy sign-in. The next backend live check is saved addresses and read-only product search on the existing preview. Verify the selected address, the product and pack, the live price, and what happens when switching between already saved addresses. Review the preview schema and release changes before applying them. Record the first verified order separately and measure whether pilot shoppers can make an accurate cart without help and come back for another shop.

## Read-only live shopping preview (enabled for one tester)

1. Live sign-in was reported successful by Karan using the existing [Grocer preview](https://grocer-redesign-preview.onrender.com/#connect). Use this entry until the Vercel landing is approved. Confirm the connected account before shopping.
2. Verify the approved Neon project, the existing `grocer_preview` schema, and the dedicated Meta test sender ID. After approval, use the preview schema owner to run `psql -X -f db/neon-preview-shopping.sql` against the preview database. Verify that Render's restricted login can use the two new tables and identity sequence and cannot create schema objects. The app startup check verifies schema and table presence.
3. After push and deploy approval, deploy only to the existing Render preview. Set `GROCER_PREVIEW_SHOPPER_NUMBER` privately to the approved WhatsApp tester's international number and enable `GROCER_PREVIEW_SHOPPING_ENABLED=true` for the supervised run. Shopping reads saved addresses and searches only. Leave checkout locked.
4. In WhatsApp send `find milk`, then try `change address` with a second saved address. If you want to verify a recheck, first use `keep` on a pack. Compare the address, pack, price, and availability with Swiggy. Record what happened without recording personal addresses or credentials.
5. If a reply is missing, check the phone and use the existing authenticated `POST /internal/connect/process` to recover queued work. Leave uncertain send claims alone. Finish sign-in before shopping. Callback finalization and the shopping worker take the same shopper lock before touching account rows. Arrange authenticated recovery and expiry cleanup before leaving shopping enabled beyond the supervised run.

## Vercel landing for self-service Connect

1. **Build the landing (implemented locally).** Adapt the existing redesign page with a clear Connect action, a static phone visual, and short sign-in instructions. Reuse the existing form and original brand assets. Check that the action and form work on mobile and desktop, including keyboard use and retry after a failed request.
2. **Publish the landing on the current site.** An authenticated Vercel preview is ready for review. Keep its protection. For the public page, first deploy the landing to the existing Render redesign service with shopping disabled. Verify the updated root and five exact static asset paths there. Add host-scoped Vercel routing for the normal root, those five assets, and Connect. Keep the existing OAuth routes first and exclude `state`, `code`, and `error` from the new normal-root rule. Keep `/privacy` and `/proof` on the existing site. Restore the prior route version if a routing probe fails.
3. **Verify from the Vercel URL.** Karan opens the same bookmark on a fresh visit, sends the prefilled WhatsApp message, completes Swiggy sign-in, and sees the result. Record this separately from the already reported sign-in from Render.

After the full project is complete, replace the static hero visual with the automatically animated shopping conversation. Use product behavior verified by then for the demo story.

## Green landing refresh

Use [21st.dev](https://21st.dev/) as a reference for the bold headline, quiet navigation and prominent product visual. Give Grocer its own layout and brand. Keep the Grocer bag shape, use a bold system sans, and use the light green palette in [DESIGN.md](DESIGN.md). The green matches the visual weight of the current blue.

1. **Implemented locally.** Lead with “Your Instamart shop, in WhatsApp.” Put the Connect form beside a static upright Grocer phone. Put the form first on mobile. Keep the sign-in steps and links to Privacy and Proof.
2. **Desktop and mobile verified locally.** Review the preview for publishing. Preserve the current Vercel entry, Render Connect endpoint, WhatsApp handoff and OAuth callback. Verify the new landing by completing the real Connect flow from the public site.
3. Keep the animated WhatsApp conversation demo for the end of the project. Remove obsolete preview font assets only as part of the approved landing rollout, after checking their callers.

## Ticket 2 remainder and ticket 3 — approved build order (2026-12-11)

1. **Confirm provider contract and address management.** Check the available address, cart and bill operations and their fields; implement listing, selecting, adding and confirming deletion of saved addresses. Cover missing fields, provider failures and address-switch rechecks locally. Use only the specifically approved throwaway address for any real address write, and ask before that write.
2. **Read the cart and show the bill.** Fetch the current cart and address, present items, quantities, all available fee lines and the provider total, with store breakdowns where supplied. Report incomplete bills as incomplete. Verify safe read-only paths with the approved tester only after the necessary permissions, and cover empty and failed responses locally.
3. **Apply explicit cart edits.** Add, remove, set quantity and clear; serialize requests per shopper, read before every replacement, preserve unrelated items and show confirmed results. Detect outside changes against the relevant snapshot and pause for shopper direction; ask the shopper to repeat the edit against the latest cart. Cover quick successive messages, duplicate delivery, outside edits and provider errors locally. Karan authorized live cart access and testing; use a bounded test and keep checkout locked.
4. **Recover and verify.** Re-read after an uncertain write before any retry or subsequent edit; block writes if the outcome remains unresolved. Exercise disconnect/reconnect, rate limits, uncertain writes and restart recovery locally. Review the provider's concurrency guarantees and document any remaining read/write race. Run the project checks and record evidence in STATUS.md without personal data.
5. **Request rollout permissions together.** Present the exact code, any schema or dependency changes, hosted deployment, safe real-provider reads and any throwaway address write for approval as applicable. A bounded live cart test is authorized; checkout and orders remain locked. Verify the real incoming free-text WhatsApp reply separately if authorized and available.

### Cart recovery storage — local and preview schema approved

Add one `shopping_cart_claim` table in the redesign preview schema, keyed by the connected shopper and deleted on disconnect. A row means a cart write remains unresolved. Store a keyed digest of the intended cart and its expiry, not the cart contents or address. Commit the row before sending a cart update and remove it only after confirmed reconciliation. After 24 hours, erase the digest but retain a content-free block until the result is resolved safely; make expiry cleanup run on a schedule. Existing workers do not modify this new table, so an older worker cannot erase a claim. Disable cart writes and check for outstanding claims before rollback; an older worker cannot enforce this new block itself. Apply an additive local and preview schema change only after approval; leave historical migrations untouched. Verify with disposable PostgreSQL before any hosted change.

## Remaining release waves — approved

1. **Finish the current slice.** Apply the approved additive preview migration with the schema owner. Verify the independent cleanup schedule and deploy cart reads first. Use the authorized tester for a bounded cart write test once scheduled cleanup and rollback checks pass. Keep checkout locked.
2. **Build independent modules in parallel.** Use one worktree each for the order history reader, the support and report preview, and the scheduled recovery worker. Order history runs only on a shopper request or with the existing personalization consent. Support prepares a report for the shopper to send. The worker authenticates wake-ups, claims due work in PostgreSQL and recovers missed work. Test each module independently with synthetic provider responses and a disposable database.
3. **Recover uncertain address writes.** Propose a separate per-shopper claim that stores the operation and a temporary keyed fingerprint of the confirmed address. Commit it before sending the write and compare a fresh address list after interruption. A previous matching address alone cannot prove a create succeeded. Block a repeat when unresolved. Expire the fingerprint and keep only the unresolved flag. Review this new schema separately before implementation and verify locally before any throwaway live address test.
4. **Integrate checkout, reorder and privacy.** Checkout uses the settled full bill, WhatsApp button approval, ₹1,000 cap and the scheduler and order reader for reconciliation. Keep unknown payments blocked and show the Swiggy support fallback. Reorder previews available matches and skipped items, merges only after consent and keeps unrelated cart items. Store only explicitly saved preferences. Inventory each module’s stored state so expiry and deletion cover it, including the agreed active-order exception.
5. **Finish tracking and pilot proof.** Use confirmed order IDs for milestones, deliver each observed milestone once, respect opt-out and use the agreed status fallback for missing ETA. Test cold starts, recovery, limits, delivery and privacy. Karan places the first real order before invitations. Start with up to five shoppers and review the agreed measures before expanding.

Merge each worktree after its own checks. Keep shared routing and schema integration in the redesign worktree, and run the full suite serially after integration.

### Address write recovery design for review

Use a separate preview table keyed by the verified shopper, with one unresolved attempt allowed per shopper. Store the operation (create or delete), expiry, and keyed digests bound to the current Swiggy sign-in. Use digests of the confirmed target and the prior matching address set so a pre-existing match cannot be mistaken for a new address. Keep raw address details in the existing encrypted, temporary confirmation only. After expiry, scrub the digests and keep only the unresolved block. Disconnect removes the row through the existing connection relationship.

Commit the row and consume the confirmation together before calling Swiggy. An affirmative provider response or an unambiguous change in a fresh saved-address list on the same connection can resolve the row. For create, require exactly one new matching entry and do not treat normalized or partial matches as proof. For delete, require a complete list with the previously confirmed address absent. When the result is inconclusive, explain how to check Swiggy and keep Grocer address writes paused. Never repeat a creation or deletion automatically. Exercise crashes, provider list pagination, duplicate matches, same-ID changes and reconnect locally. Verify the approved cleanup schedule before enabling a throwaway test.
