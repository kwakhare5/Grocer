# Grocer technical spec

Status: approved by Karan on 2026-12-08. Product requirements: [PRD-REDESIGN.md](PRD-REDESIGN.md). One release, beginning with an invite pilot.

## Runtime

- Use one Python 3.12 FastAPI application on Render Free. Keep WhatsApp, Swiggy, shopping, checkout, delivery, and privacy in separate modules in the same application.
- Serve the English landing and privacy pages on Vercel with HTML, CSS, and minimal JavaScript. The landing page has a Connect Swiggy action. Start the phone ownership check from that page and send the Swiggy sign-in link only to the matching WhatsApp sender. Keep the approved Vercel OAuth redirect. FastAPI validates expiry and single use of the connection code and handles OAuth state, PKCE, token exchange, and refresh.
- Use Neon PostgreSQL for the pilot. Use an empty local PostgreSQL database with synthetic data in development and CI. Propose a fresh schema for Neon. Leave the 10 historical migration files unchanged and review the new migration separately before applying it. Do not copy existing customer data.
- Use the approved Groq model to understand messages and draft replies through a typed interface. Python validates and dispatches every action. The model never calls Swiggy or authorizes a write.
- Use QStash for authenticated wake-up requests. Keep pending jobs and their next run times in PostgreSQL. Queue messages contain an opaque job reference, no shopper or payment data. Verify signatures and claim jobs atomically. A bounded recovery schedule finds due work missed by an earlier dispatch. Choose frequencies after checking cold starts, Swiggy polling windows, and provider quotas with test traffic.

## WhatsApp processing and shopping state

1. Verify the incoming WhatsApp request. Save each event once, using its provider event ID, before acknowledging it. If the database write fails, do not acknowledge successful receipt. Expire stored chat content after 24 hours.
2. Process saved events separately. Keep events for a shopper in their accepted order and allow only one cart change in progress for that shopper. Different shoppers can proceed independently. If Swiggy may have accepted a cart write, re-read the live cart before applying a later change.
3. The conversation module understands the request and holds a temporary draft of the shopper's intended items and quantities. Shopping checks address, stock, price, and the live cart. Swiggy is the source of truth for the actual cart, total, order, and payment status. Replies describe confirmed results or state that a result is still uncertain.
4. PostgreSQL owns pending work and its due time. QStash sends signed wake-ups. The handler claims due work atomically. A periodic recovery job picks up missed work, including jobs saved before a wake-up could be sent. Commit cart and address claims before the provider write. Reconcile before retrying. When comparison digests expire, scrub them and preserve a block without the original details. Reclaiming work does not authorize repeating an external write with an uncertain outcome.
5. If refreshing the Swiggy connection fails, reconnect can restore the temporary draft. Re-read the current cart, show the current bill, and require a fresh tap before checkout. Never resume an old approval automatically.

## Natural language and verified advice

Route supported shopper prose through one typed interpretation boundary with the minimum relevant conversation state. Represent independently actionable steps, dependencies, unresolved references and missing fields. Python binds each request to verified shopper state and exact provider entities before choosing a permitted action. The model cannot invent entity IDs, execute tools, grant consent, or authorize checkout. Keep transport validation, prefilled ownership handoff, OAuth, interactive callback validation, deduplication and write claims deterministic.

Use the last relevant shown results or active question to resolve natural follow-ups. Keep selection, confirmation and snapshot identifiers internal or in opaque interactive payloads. Validate references again after queued messages, outside edits, reconnects and expiry. Allow an independent write only after resolving its own target and applying existing safety gates. Do not imply Swiggy can make several changes atomically. For linked requests, resolve all details first and stop on failure or uncertainty. Report any confirmed partial outcome.

Collect addresses through a context-aware flow. Keep raw address, phone, tokens and payment details away from Groq. Validate and normalize private input server-side, ask only for missing fields, and send required details only to the authorized provider. Preserve the existing privacy expiry and exact-target recovery checks.

Generate tips from typed Swiggy evidence. Compare only compatible units and eligible live offers. Only a verified current offer or rule plus sufficient verified price and fee inputs can justify a savings claim. A past basket price, ambiguous offer, generic price threshold, or mismatching bill is insufficient. Suggestions never trigger test writes or alter shopper state. If evidence is missing, omit advice.

## Whole-project conversation

In the shared path, give Groq a system prompt and the cleared shopper message in separate roles. Allow flexible interpretation across phrasing and products. Expect one typed interpretation with an unresolved outcome when needed. Screen private details locally before calling Groq. Enforce action authority, exact pack binding, fresh provider checks, confirmations, and replay protection in Python. A shopping list is one turn with one combined eligible cart update and one verified final bill. Checkout stays locked. See [BUILD-TICKETS.md](BUILD-TICKETS.md#conversation-qualification-before-expansion) for the qualification order.

**Approved December 14, 2026.** Make the approved product experience work across Connect, shopping, addresses, cart and bill, orders and tracking, reorder, preferences, privacy, support and checkout. The current router recognizes some exact phrases before consulting Groq. That fallback receives little context and dispatches reads only. Small additions to phrase lists leave the same gap across the rest of the product.

**Design.** Route ordinary shopper text through one interpretation interface. Give the existing Groq adapter a vetted, minimal view of the current turn and relevant context. Return typed proposed actions with the requested operation, any references, missing details and dependencies. Python resolves references against the latest relevant reply and rechecks provider state. A unique, current match can proceed through existing checks. An ambiguous or stale reference gets one focused question. Independent clear actions can proceed. Linked changes wait until their required details are known. Report partial results when Swiggy cannot perform several actions atomically.

For a quantity follow-up, a standalone one-pack cart reply can establish a reference for five minutes after Meta accepts it. Recheck the preceding turn, Swiggy account, cart fingerprint and pack before changing anything. A failed send, intervening turn or uncertain match requires clarification.

**Safety and privacy.** Keep protocol events, identity checks, approval taps, private address collection, claims and provider validation deterministic. Keep raw private data, provider IDs and credentials outside the model. If text or context cannot be safely shared, handle it locally or ask for the minimum missing detail. Invalid plans, service timeouts and unverified targets cannot cause a write. Preserve exact approvals, the budget cap, provider pacing, no substitution without consent, deduplication and recovery.

**Acceptance.** Exercise every supported journey through signed webhooks or its public entry. Give equivalent requests several phrasings, including punctuation variants, references, corrections, negation, and independent or linked requests. Verify replies and resulting state, including zero writes in unclear or unsafe cases. Review the failures as a group and keep fresh scenarios out of the cases used to tune the implementation. Clearly label scripted, real provider and real WhatsApp evidence.

**How verification runs.** The agent prepares fixtures, runs evaluations, reviews fixes and records results. Prefer independent live verification through an available, approved WhatsApp sender and recipient, and approved preview accounts and Swiggy tools. Synthetic webhooks are local evidence. When a real sender or eligible account is unavailable, record the missing capability and continue other work. Bring Karan in for decisions outside the agreed scope, required account steps, or the first real order. Group any remaining human checks. Existing checkout, access and spending limits apply.

## Checkout and delivery

1. Read the current Swiggy cart and payment options, show the full bill, and create a short-lived approval tied to the shopper, exact cart, address, payment choice, and total.
2. On a valid WhatsApp button tap, recheck the approval and current cart. Refuse changed, expired, or over-₹1,000 checkouts. Atomically claim the approval and persist the attempt before calling Swiggy. Duplicate taps cannot claim the same approval.
3. If a request may have reached Swiggy, treat the result as unknown until reconciled against current cart, order history, and payment status when available. Keep cart writes, retries, and new checkout attempts through Grocer blocked while payment is pending or the outcome is uncertain. Keep status checks available. An empty order history alone does not establish failure. Confirm only after terminal payment success and only if Swiggy has not already confirmed. Handle each store result separately, with fresh approval for any safe retry.
4. Schedule follow-up checks at Swiggy's allowed cadence and honor Retry-After. Store milestone notification state per order and respect the shopper's opt-out. Do not blindly resend if a notification send has an uncertain result.

## Privacy and verification

- Validate incoming WhatsApp requests and keep OAuth credentials and provider keys server-side. Retain only necessary records, encrypt stored Swiggy credentials, and keep raw messages, tokens, and provider IDs out of customer replies and logs.
- Test expiry and deletion through shopper-facing actions. During an unresolved order, retain only the minimum needed to resolve it, then purge it. Use the order history only when the shopper opted in to suggestions or asks for history or a reorder.
- Exercise behavior at the WhatsApp webhook, connection callback, and scheduled-job interfaces. Use real local PostgreSQL for claims and concurrency. Use recorded or scripted provider responses at the HTTP boundary for offline failure scenarios, clearly labeled as simulated.
- Keep live checkout locked during development. Pilot gates include signed webhook handling, cold-start response, recovery after interrupted work, no duplicate checkout or notification, privacy cleanup, and measured Render, Neon, QStash and Swiggy usage. Karan performs the first real order after handoff.
