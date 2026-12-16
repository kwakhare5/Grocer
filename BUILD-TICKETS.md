# Grocer build tickets

One release. The original eight release tickets and the December 14 conversation improvements are approved. Each ticket includes a check through the shopper or job interface.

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

## Next build wave

### Conversation qualification before expansion

1. Verify local privacy screening on fresh inputs, including unfamiliar product words and private details in otherwise ordinary shopping messages.
2. Qualify the system prompt and typed interpretation using the existing free Groq key. Verify reads versus writes, counts, corrections, and conditional clauses through the worker.
3. Check real Swiggy reads independently of cart-write proof. Use approved read-only MCP and disposable PostgreSQL, with checkout locked.
4. Verify one combined cart update and final bill using signed local tests. Cover confirmation, stale state, replay, and conditions. Retire earlier routes only after parity and rollback review.

This is the execution order for release tickets 1–8. Each wave records what passed, what still needs work, and whether the evidence is local or live.

| Order | Work | Ready when |
|---|---|---|
| 1 | Audit every shopper journey and supported provider capability. Build a baseline across normal wording, follow-ups, errors and combined requests. | Each supported action and honest unsupported response has a journey, a proof target and any known implementation gap recorded. |
| 2 | Put the shared interpretation and reference interface through one complete shopping slice. Start with search, cart read and a bounded cart edit on disposable data. | Several phrasings reach the same safe action. Exact references resolve against current state, while stale or ambiguous targets cause zero writes. Review the interface before widening use. |
| 3 | Extend the shared interface to the remaining journeys. Run independent slices in isolated worktrees after wave 2. | Address, order, reorder, privacy and support behavior works through ordinary English. Connect and checkout keep their required confirmations. Equivalent legacy behavior is covered before removing customer-facing phrase dependencies. |
| 4 | Review and qualify the integrated release. | Signed journeys, an independent review, full applicable checks, and recovery and privacy cases pass. Record preview and approved live provider evidence, including cart restoration, the limited test address, and observed quota headroom. |
| 5 | Qualify first order and pilot. | Resolve the checkout and bill gates, prove applicable tracking and rollback behavior, and record Karan's first real order before invitations. Finish the approved landing follow-up after full-flow proof. |

Pause phrase-by-phrase live retests during the audit and shared design work. Resume live verification when it answers a release question that local tests cannot. The agent handles routine checks and uses only approved test identities and environments.

## Conversation audit

| Journey | What to carry forward | What the existing checks miss |
|---|---|---|
| Connect and reconnect | Sender check, single-use handoff and durable callback | Fresh public landing through first shopping request |
| Search, cart and bill | Verified offers, fresh cart and safe edit claims | Several independent requests, references to the last reply, corrections, and unusual wording with the same meaning |
| Addresses | Private local collection and confirmation bound to the exact address | Switching with an active list and a complete create/delete journey on the approved test address |
| Orders, tracking and reorder | Verified order and pack identities, opt-out and no silent substitutes | General interpretation still does not dispatch history or tracking. Real pack and milestone proof needs real orders. |
| Privacy, preferences and support | Consent, screened replies and minimum retained state | Support beside independent shopping requests, preview setting gates and observed idle deletion |
| Checkout | Exact button approval, budget cap and durable recovery in simulation | Approved recent bill and first-order path under the existing lock and release rules |

## Release checks that need real services

- Verify Connect from the public landing. Keep normal Vercel routes, the allowlisted OAuth callback, and the public privacy and proof pages working.
- Check recurring recovery before opening a tester write window. Bind cart and address changes to fresh provider state. Verify exact cart restoration and a single throwaway address create/delete. Pace live provider calls at least 25 seconds apart.
- Verify live privacy and support behavior, idle expiry, retry limits, free-tier headroom, and recovery and rollback. Close writes and check unresolved claims before rollback. Older builds may leave writes unprotected. Keep scheduled claim cleanup active.
- Verify real history pack identity and tracking where the provider supplies enough data. Keep ambiguous payments blocked and direct the shopper to Swiggy for help. Defer the animated landing demo until the full flow is proven.
- Verify account-specific Swiggy tools and UPI eligibility, Meta recipient onboarding, and who owns pilot monitoring and incidents. After Karan's first real order and release qualification, start with up to five invited shoppers. Review cart accuracy, completed orders, repeat use and unresolved errors before expanding.
