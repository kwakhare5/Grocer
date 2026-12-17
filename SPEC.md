# Grocer backend specification

Product behavior lives in [PRD.md](PRD.md). Build order and acceptance live in [BUILD-TICKETS.md](BUILD-TICKETS.md). This is the approved target. [STATUS.md](STATUS.md) records evidence for the existing preview and the replacement separately.

## Runtime and seams

Use one FastAPI backend, one PostgreSQL-backed work queue and state store, and the Groq openai/gpt-oss-120b adapter. Keep one deployable application with separate transport, conversation, shopping, account, checkout, privacy, and recovery modules. Swiggy owns provider cart, addresses, price, stock, and order/payment status. PostgreSQL owns inbox, work claims, references, confirmations, preferences, and pending outcomes. An authenticated scheduled trigger only wakes the worker. Repeated wakes rely on durable claims to avoid duplicate effects.

Verify webhook signatures and configured sender identity. Durably deduplicate before acknowledgement. Recover pending work on wake. Bind button actions to shopper, account generation, action, target and expiry. OAuth ownership, callbacks and buttons bypass interpretation. Refresh tokens before asking the shopper to reconnect. Preserve queued intent, then revalidate state and consent before resuming.

The Connect landing hands off to WhatsApp. WhatsApp sends signed events to [FastAPI](grocer_backend/app.py), which records work in PostgreSQL. [Scheduled recovery](grocer_backend/scheduled_recovery.py) wakes the worker. The worker calls Groq for interpretation and Swiggy for verified facts and permitted effects, then queues the reply for WhatsApp. [Cart validation](grocer_backend/cart.py), [product binding](grocer_backend/product_binding.py), and [checkout approval](grocer_backend/checkout_approval.py) own their respective checks. Preserve preview configuration and applied SQL for rollback until cutover.

## Conversation

### What stays

Groq interprets everyday shopping requests; it does not choose what Grocer is allowed to do, call Swiggy, or tell the shopper a change succeeded. Keep the existing free Groq adapter and model as the comparison baseline. Python owns privacy, permissions, exact pack and quantity binding, conditions, consent, provider calls and verified replies. Swiggy remains the authority for stock, prices, cart, bill and order/payment status.

Keep private collection local. Share only independently cleared text and the minimum relevant context, with request-scoped references to prior accepted replies. Never send private labels, contact details, provider IDs, tokens or private history to the model. In a mixed private/public request, serve a public sibling only if it is independently cleared and safe to separate; omission must not change its meaning.

### What changes

Use one interpretation path for ordinary shopping. Give the model a small job: express the shopper's intended effect, including any condition, negation, correction or unresolved reference that changes it. Use the smallest typed response that can represent those cases. Do not require a verbatim partition of the whole message or make the model describe how to execute it. Prove what evidence Python actually needs to verify the effect rather than dropping evidence checks altogether. A parseable response, the same model agreeing with itself, and a shopper tap are not proof of correct interpretation by themselves.

Aim for one model call on the ordinary path. Replace the routine second call only after a simpler check proves equivalent protection against wrong effects. Do not add keyword routing, blind retries, or another model or router as a production fallback. Compare the plain and structured requests on the same synthetic cases; score the final effect, private egress and latency separately from format and provider errors. Use fresh wording before accepting the replacement.

Apply clear adds, quantity changes and removals of specific packs without a tap only after validating the full effect against the shopper's request and current Swiggy state. Ask only about the missing detail or for fresh consent on a higher quoted price. Clearing the entire cart requires one exact, current WhatsApp tap. Checkout always requires its own physical tap. Do safe independent requests even if a sibling needs clarification; never drop a condition to make an edit proceed. Batch compatible effects into one update, read back the result, and show one verified bill.

### What comes out first

Before resuming replacement work, remove the old shopping entry points and their exclusive code on the isolated branch, split the oversized worker by responsibility, and repair and exercise the verification workflow. Preserve unrelated account, checkout, privacy and recovery behavior, including locking and durable claims. Broken shopping journeys caused by the intentional cut are recorded, not rebuilt during this gate. Rollback remains in the previous Git revision and preview configuration; it does not require retaining a second route in the candidate. The ordered gate and its evidence are in [BUILD-TICKETS.md](BUILD-TICKETS.md).

Start each slice by tracing callers and freezing signed journeys against the old behavior. Remove proven-unused code and superseded instructions before building replacements. For reachable code, cut that slice's old entry points first on the isolated branch, show the intended signed failures, and build the replacement into the existing owner. Do not add a third shopping path or keep phrase shortcuts as a fallback inside the candidate. Delete old helpers when their last caller is gone; shared owners remain until their other routes move. Keep the previous working revision and preview configuration available for rollback. Keep the full Swiggy reference, verification fixtures, unique evidence and applied migrations.

## Effects and recovery

Serialize effects per shopper; record the event and exact write claim before a provider mutation. Shorten database transactions that span model or provider waits only after verifying that shopper isolation, deduplication and durable claims still hold. Revalidate account, freshness, cart fingerprint, current address, conditions and approval before claiming. Unknown, stale, queued against changed state, invalid or unauthorized effects cause no affected writes. An outside write can race the final provider read. Re-read after any uncertain dispatch and compare the observed effect. Never blindly retry. Return a verified result and truthful partial status, with a complete bill whenever required by the PRD. Explicit provider failures never validate as success.

Checkout requires a physical tap bound to exact bill, cart, address and payment option, a current provider recheck, and a single durable claim. Cap at ₹1,000 including fees. An uncertain order or payment locks cart and money writes while reads and reconciliation continue. Empty history alone never establishes failure. Confirm only after verified terminal payment success and only if Swiggy has not already confirmed. Honor provider pacing and Retry-After. Keep checkout locked in all build and ordinary test environments.

Keep secrets server-side, encrypt stored credentials and apply the 24-hour minimization policy. Close customer access at disconnect or deletion immediately. For an unresolved order or payment, keep recovery-only access encrypted and limited to reconciliation. Revoke it and purge the remaining record when resolved.

## Acceptance and cutover

Use signed webhooks and disposable PostgreSQL with HTTP fixtures. Capture model payloads, plan validation, provider calls, durable effects, and customer replies. Separate scripted provider, separately authorized real-model holdout, and live WhatsApp evidence. Stop expansion if the held-out path cannot support varied ordinary wording safely. Preserve applied migrations. Decide exact hosting and cutover after dependency inventory and verification; switching, live calls, and destructive or schema operations need authorization.
