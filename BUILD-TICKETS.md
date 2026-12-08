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

## How we verify behavior

Use a few representative tests for each durable rule. Add a new case when it catches a different broken rule or reproduces a discovered bug.

- **Identity and authority.** Only the matching WhatsApp sender can redeem a connection code. Only a fresh, matching approval can start checkout.
- **State and recovery.** Repeated events cannot apply the same action twice. Work survives restarts. An uncertain payment or order cannot start a second checkout.
- **Accuracy and consent.** Show what changed in the cart and why. Require consent for substitutions and for suggestions from order history.
- **Privacy.** Expire chat content and delete user data as specified, with only the active-order exception.

Keep live verification separate. Record the first verified order and measure whether pilot shoppers can make an accurate cart without help and come back for another shop.
