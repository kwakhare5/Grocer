# Grocer backend specification

Product behavior lives in [PRD.md](PRD.md). Build order and acceptance live in [BUILD-TICKETS.md](BUILD-TICKETS.md). [STATUS.md](STATUS.md) records evidence for the existing preview and the replacement separately.

## Complete rebuild — approved December 17, 2026

Karan approved a complete application rebuild rather than deleting and replacing the old implementation in slices. This plan supersedes the cleanup-first implementation sequence below; its safety and product requirements still apply unless the plan changes them.

### Goal and approach

Build Grocer again as one coherent application, not a new shopping path alongside the old one. Remove the old application implementation as one planned cut, then rebuild the complete product described in [PRD.md](PRD.md). The app may be nonfunctional between the cut and completion. Use `grocer-cleanup-ai-proof` as the integration branch; isolated worktree branches merge into it, not `main`. Keep the prior Git revision available for reference and rollback; do not deploy during the rebuild.

The preferred shopping design is one Groq model and one interpretation per ordinary message, with Python independently validating privacy, intent evidence, permissions, current provider state and effects. This is a hypothesis until verified. Never weaken safety to meet a one-call target or use a second model as an unapproved fallback.

### Product and safety boundaries

Recreate the website-to-WhatsApp connection, sender verification and Swiggy OAuth; product search and browsing; address selection and management; cart edits, complete bills and safe confirmations; history, status, reorder and support; privacy controls; and checkout with payment recovery. Keep checkout locked during development. Preserve the requirements for no private data sent to Groq, exact and current consent, replay protection, no duplicate effects, verified provider outcomes and the ₹1,000 checkout cap.

The old tests and verification helpers are not assumed correct or automatically retained in the new implementation: evaluate what they prove and rebuild verification as needed. Do not remove a failing check merely to make results green; replace it with a meaningful equivalent when its behavior remains required. Use the library's `create-verification-skill` and `maintain-verification-skill` workflows to build and prove the new project-local verification skill.

Application source replacement does not require deleting a database, rewriting applied migrations, deleting Git history, touching a real account or changing a hosted service. Those actions are outside this proposal and require separate explicit authorization. Keep existing encrypted data and applied migrations untouched unless a separately approved data policy says otherwise.

### Acceptance

Verify each new user-facing capability through the highest practical public boundary with disposable local state and scripted provider responses; exercise every feature in the rebuilt verification map and retain raw evidence. Report local, real Groq, read-only Swiggy and real WhatsApp evidence separately.

Before any live-provider qualification, freeze cases, scoring, corpus digest, budget and prerequisites and obtain separate authorization. Compare the one-call candidate with an appropriate baseline on at least 100 unseen synthetic cases; target at least 95% correct overall with category results, zero observed wrong or duplicate writes and privacy leaks, and model-call p95 under eight seconds. Report provider tokens, price, cost, timeouts and latency or mark them unknown. Use the existing free tier only. Local test results alone do not qualify the AI or live checkout.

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

Aim for one Groq model and one model call per ordinary shopping message. Separate messages are processed in order per shopper; this is different from interpreting the same message twice. The current candidate can ask the same model for a second interpretation. Replace that routine second call only after a simpler check proves equivalent protection against wrong effects. Do not add keyword routing, blind retries, or another model or router as a production fallback. Compare one-call and current two-call behavior on the same synthetic cases; score the final effect, private egress and latency separately from format and provider errors. Use fresh wording before accepting the replacement.

The local privacy screen is an implementation, not a required algorithm. A replacement must keep private details out of Groq while measuring legitimate requests blocked in error. A typed response makes actions machine-readable; valid format or a stored response does not prove the request was understood or a provider effect occurred.

Apply clear adds, quantity changes and removals of specific packs without a tap only after validating the full effect against the shopper's request and current Swiggy state. Ask only about the missing detail or for fresh consent on a higher quoted price. Clearing the entire cart requires one exact, current WhatsApp tap. Checkout always requires its own physical tap. Do safe independent requests even if a sibling needs clarification; never drop a condition to make an edit proceed. Batch compatible effects into one update, read back the result, and show one verified bill.

### What comes out first

Before resuming the product build, trace and remove obsolete shopping entry points and exclusive code, split the oversized worker where responsibilities become clearer, and prepare the one-call evaluation. Integrate isolated worktree branches into `grocer-cleanup-ai-proof`, not `main`. Preserve unrelated account, checkout, privacy and recovery behavior, including locking, persisted sessions and durable claims. Broken shopping journeys caused by the intentional cut are recorded. Rollback remains in the previous Git revision and preview configuration; it does not require retaining a second route in the candidate. The ordered gate and its evidence are in [BUILD-TICKETS.md](BUILD-TICKETS.md).

Start each slice by tracing callers and freezing signed journeys against the old behavior. Remove proven-unused code and superseded instructions before building replacements. For reachable code, cut that slice's old entry points first on the working branch, show the intended signed failures, and build the replacement into the existing owner. Do not add a third shopping path or keep phrase shortcuts as a fallback inside the candidate. Delete old helpers when their last caller is gone; shared owners remain until their other routes move. Persisted state is a caller: do not discard or rewrite old session data without a reviewed, separately authorized policy. Keep the previous working revision and preview configuration available for rollback. Keep the full Swiggy reference, verification fixtures, unique evidence and applied migrations.

## Effects and recovery

Serialize effects per shopper; record the event and exact write claim before a provider mutation. Shorten database transactions that span model or provider waits only after verifying that shopper isolation, deduplication and durable claims still hold. Revalidate account, freshness, cart fingerprint, current address, conditions and approval before claiming. Unknown, stale, queued against changed state, invalid or unauthorized effects cause no affected writes. An outside write can race the final provider read. Re-read after any uncertain dispatch and compare the observed effect. Never blindly retry. Return a verified result and truthful partial status, with a complete bill whenever required by the PRD. Explicit provider failures never validate as success.

Checkout requires a physical tap bound to exact bill, cart, address and payment option, a current provider recheck, and a single durable claim. Cap at ₹1,000 including fees. An uncertain order or payment locks cart and money writes while reads and reconciliation continue. Empty history alone never establishes failure. Confirm only after verified terminal payment success and only if Swiggy has not already confirmed. Honor provider pacing and Retry-After. Keep checkout locked in all build and ordinary test environments.

Keep secrets server-side, encrypt stored credentials and apply the 24-hour minimization policy. Close customer access at disconnect or deletion immediately. For an unresolved order or payment, keep recovery-only access encrypted and limited to reconciliation. Revoke it and purge the remaining record when resolved.

## Acceptance and cutover

### Verification rebuild — proposed

Rebuild the project-local verification approach using the library's `create-verification-skill` and `maintain-verification-skill` workflows. Re-inventory user-facing journeys against current source, then reconcile the existing skill, feature map and helpers rather than assuming either the app or the old verification is correct. Preserve existing tests and historical evidence; do not weaken checks or remove a failing journey to make the suite green. Report each failure as product behavior, obsolete expectation, verification defect or unresolved, with evidence.

Prove launch, Doctor, every mapped local feature, evidence retention and teardown using disposable local state and scripted provider boundaries. Clearly separate these results from real Groq, read-only Swiggy and actual WhatsApp delivery. Real-provider qualification remains a separate, budgeted authorization; no live writes, paid usage or checkout are authorized by this rebuild.

Use signed webhooks and disposable PostgreSQL with HTTP fixtures to test safety and failure scenarios that cannot be triggered safely on a real account. Such tests supplement, not replace, separately authorized real Groq and read-only Swiggy MCP qualification. Capture model payloads, plan validation, provider calls, durable effects, and customer replies without collecting secrets or private account details.

Before live evaluation, freeze the case mix, expected outcomes, scoring rules, corpus digest, call budget and account prerequisites and obtain separate authorization. The final target is 100 unseen synthetic cases, staged to avoid provider limits, with at least 95% correct overall and category-level results. Include corrections, add versus set, ambiguity, privacy, sequential messages, duplicates and failures. Report zero observed wrong or duplicate writes and private-data leaks as required results, not as proof of impossibility. Use local controlled effects for write and failure scenarios; live Swiggy calls remain read-only with cart fingerprints before and after, no Meta sends and checkout locked.

Compare both variants on identical cases and report model-call and end-to-end latency, p50 and p95, timeouts, calls, provider-reported tokens, and estimated cost using a dated applicable price. Target model-call p95 under eight seconds; do not present local or worker latency as real WhatsApp delivery. Mark unavailable usage or pricing as unknown. Use the existing Groq free tier only; stop when cost or quota cannot be verified, on rate limits or blocklist warnings, and respect provider pacing and Retry-After. Do not reuse exposed cases as unseen qualification. Stop expansion and report failures if the thresholds are not met. Preserve applied migrations. Switching, live calls, and destructive or schema operations need authorization.
