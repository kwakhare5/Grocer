# Grocer backend specification

Product behavior lives in [PRD-REDESIGN.md](PRD-REDESIGN.md). Build order and acceptance live in [BUILD-TICKETS.md](BUILD-TICKETS.md). This is the approved target. [STATUS.md](STATUS.md) records evidence for the existing preview and the replacement separately.

## Runtime and seams

Use one FastAPI backend, one PostgreSQL-backed work queue and state store, and the Groq openai/gpt-oss-120b adapter. Keep one deployable application with separate transport, conversation, shopping, account, checkout, privacy, and recovery modules. Swiggy owns provider cart, addresses, price, stock, and order/payment status. PostgreSQL owns inbox, work claims, references, confirmations, preferences, and pending outcomes. An authenticated scheduled trigger only wakes the worker. Repeated wakes rely on durable claims to avoid duplicate effects.

Verify webhook signatures and configured sender identity. Durably deduplicate before acknowledgement. Recover pending work on wake. Bind button actions to shopper, account generation, action, target and expiry. OAuth ownership, callbacks and buttons bypass interpretation. Refresh tokens before asking the shopper to reconnect. Preserve queued intent, then revalidate state and consent before resuming.

The Connect landing hands off to WhatsApp. WhatsApp sends signed events to [FastAPI](grocer_backend/app.py), which records work in PostgreSQL. [Scheduled recovery](grocer_backend/scheduled_recovery.py) wakes the worker. The worker calls Groq for interpretation and Swiggy for verified facts and permitted effects, then queues the reply for WhatsApp. [Cart validation](grocer_backend/cart.py), [product binding](grocer_backend/product_binding.py), and [checkout approval](grocer_backend/checkout_approval.py) own their respective checks. Preserve preview configuration and applied SQL for rollback until cutover.

## Conversation

### Model freedom and application controls

Give Groq a system prompt that defines its job and lets it interpret the shopper's own wording, including slang, unfamiliar products, corrections, and several requests in one message. Send the cleared message in a separate user role. Ask for one typed interpretation of the whole turn with an explicit unresolved outcome. Give the model freedom over meaning and phrasing within that task. Treat a valid JSON response as a proposed interpretation that can still be wrong.

Apply controls at three points. Before Groq, screen for private data locally and share only the text and context needed to interpret the request. Use request-scoped references and keep addresses, phone numbers, account identifiers, tokens, and private history local. If removing a private detail would change the request, ask locally. During interpretation, use the system prompt and a small output schema for intent, quantities, conditions, references, and uncertainty. After interpretation, Python validates evidence, binds references against current Swiggy state, and enforces permissions, confirmation, and recovery. Groq has no tool or account access. Checkout stays locked.

Use the existing free-tier Groq key and GPT-OSS 120B at high reasoning as the baseline. Runtime limits bound latency and resource use. They do not define which customer phrases work. Measure semantic correctness, privacy, provider failures, and latency with fresh requests before changing the model or widening the release.

Ordinary text uses one interpretation path. Private collection stays local. Construct outbound data from a cleared clause in the shopper's own wording and typed facts from the latest relevant accepted reply. Send request-scoped aliases, such as one visible cart pack with quantity two. Keep provider IDs, transcripts, private labels, and the local alias mapping in Python. Mark omitted spans as unavailable. Skip a clause if omission can change its meaning. Send an independent public clause in a mixed private turn only when its clearance and independence can be established locally. An unfamiliar shopping word alone is not a reason to block the message.

Validate strict action kinds, source ranges or aliases, quantity, units, and explicit conditions and dependencies against the actual input. Represent unresolved independent clauses with exact source evidence and no effect, so an understood sibling can proceed when independence is verified. The proposal grants zero write authority. A valid range cannot prove that the model preserved negation, conditions, or intent. When a proposed exact effect is clear but independent authority is insufficient, require fresh action-bound confirmation. An unresolved or hidden condition blocks the effect. Confirming a proposal cannot silently drop it. Direct clear changes remain the product target and require independent validation of the full effect. Keep protocol formats and safety deterministic, with no phrase routing for ordinary text.

Resolve exact targets against current account generation and provider state. Require eligible, current exposure for contextual references. Enforce capability permissions, exact confirmations and consent centrally. Execute independent groups separately. Linked changes wait until relevant details and conditions are verified. Combine compatible cart changes into one verified replacement; report real outcomes if operations cannot be atomic. Read operations do not mutate shopper settings.

## Effects and recovery

Serialize effects per shopper; record the event and exact write claim before a provider mutation. Revalidate account, freshness, cart fingerprint, current address, conditions and approval before claiming. Unknown, stale, queued against changed state, invalid or unauthorized effects cause no affected writes. An outside write can race the final provider read. Re-read after any uncertain dispatch and compare the observed effect. Never blindly retry. Return a verified result and truthful partial status, with a complete bill whenever required by the PRD. Explicit provider failures never validate as success.

Checkout requires a physical tap bound to exact bill, cart, address and payment option, a current provider recheck, and a single durable claim. Cap at ₹1,000 including fees. An uncertain order or payment locks cart and money writes while reads and reconciliation continue. Empty history alone never establishes failure. Confirm only after verified terminal payment success and only if Swiggy has not already confirmed. Honor provider pacing and Retry-After. Keep checkout locked in all build and ordinary test environments.

Keep secrets server-side, encrypt stored credentials and apply the 24-hour minimization policy. Close customer access at disconnect or deletion immediately. For an unresolved order or payment, keep recovery-only access encrypted and limited to reconciliation. Revoke it and purge the remaining record when resolved.

## Acceptance and cutover

Use signed webhooks and disposable PostgreSQL with HTTP fixtures. Capture model payloads, plan validation, provider calls, durable effects, and customer replies. Separate scripted provider, separately authorized real-model holdout, and live WhatsApp evidence. Stop expansion if the held-out path cannot support varied ordinary wording safely. Preserve applied migrations. Decide exact hosting and cutover after dependency inventory and verification; switching, live calls, and destructive or schema operations need authorization.
