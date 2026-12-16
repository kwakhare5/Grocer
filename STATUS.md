# Grocer status

**December 16, 2026 · Local main passed verification. Live shared-shopping qualification is open.**

## Current decisions

- Use the existing free-tier Groq key with GPT-OSS 120B at high reasoning and a 3,072 completion-token cap. Compare Qwen 3.8 27B on the same fresh requests only if needed.
- Screen private details locally and let Groq interpret cleared text in the shopper's own words. The system prompt and typed response describe intent. Python validates the proposal, checks Swiggy state, and controls execution.
- One shopping list gets one combined update and one verified final bill. The current shared prototype requires a combined confirmation for cart edits. Direct clear edits remain a product target after qualification. Checkout stays locked.

## Verified and open

- December 16, 2026, consolidated local `main`. Disposable loopback PostgreSQL with checkout locked. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `332 passed in 129.19s (0:02:09)`. `python -m ruff check --no-cache .` → `All checks passed!`. Both web JavaScript syntax checks and Git whitespace checks exited 0. Applied migrations match `cb74348`. Hosted and live-worker qualification remain open.

The signed local suite used scripted Groq, Swiggy, and Meta responses. It verified a two-item replacement with one confirmation and one final bill. Separate real Groq probes showed that the model can interpret colloquial additions, a removal, and a condition using a suitable schema. Separate read-only Swiggy MCP probes returned a full bill and three valid searches, with a matching cart fingerprint before and after. The integrated live worker attempt hit a catalog false positive before Groq dispatch. The shared route remains qualification-only.

The last recorded preview is `cb44a54` with its tester write window closed. Hosted state was not rechecked during the local consolidation.

| Shopper journey | Built | Recorded live evidence | Still open |
|---|---|---|---|
| Connect and search | Website handoff, WhatsApp ownership check, Swiggy sign-in and product search | Preview sign-in and a priced WhatsApp search | Fresh journey from the public landing, mobile and reconnect checks |
| Cart and bill | Reads, named edits, short-lived one-item references, bill checks and recovery | WhatsApp cart read. One complete bill; a later direct read did not reconcile | Broader free-form edits, approved WhatsApp edit and exact restoration, reliable full bill before checkout |
| Saved addresses | List, select, add, delete and recovery paths | Saved address used in the search journey | Verify natural follow-ups, address-switch behavior and one approved throwaway create/delete |
| History, reorder and tracking | Scoped history and tracking reads, reorder preview, preferences and scheduled tracking | Swiggy returned empty recent history and 17 Go To Items packs | WhatsApp history, exact real past-order pack IDs, real milestone delivery |
| Privacy, support and recovery | Privacy and support paths covered locally, including a signed help and draft journey. Some preview account changes are gated | Ten scheduled recovery wakes returned HTTP 204 | Live privacy and support journeys, measured idle expiry and final purge |
| Checkout and pilot | Checkout exercised locally with simulated providers | Checkout locked on the preview | Reviewed first-order path, Karan's first real order, then pilot gates |
## What happens next

Resume at G3 in [BUILD-TICKETS.md](BUILD-TICKETS.md). Fix the privacy-screen false positive and qualify the shared worker on fresh wording with real Groq and approved read-only Swiggy MCP. Check that sensitive details stay local and the cart fingerprint remains unchanged. Keep live writes and checkout closed during qualification. The [chat handoff](.scratch/HANDOFF.md) records local verification files.

Earlier provider probes, superseded decisions, and milestones are available in Git at `b5404ec`.
