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
