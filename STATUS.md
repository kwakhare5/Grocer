# Grocer redesign status

**December 16, 2026 · Preview works for some journeys. Shared-shopping qualification is still open.**

| Shopper journey | Built | Verified live | Still open |
|---|---|---|---|
| Connect and search | Website handoff, WhatsApp ownership check, Swiggy sign-in and product search | Preview sign-in and a priced WhatsApp search | Fresh journey from the public landing, mobile and reconnect checks |
| Cart and bill | Reads, named edits, short-lived one-item references, bill checks and recovery | WhatsApp cart read. One complete bill; a later direct read did not reconcile | Broader free-form edits, approved WhatsApp edit and exact restoration, reliable full bill before checkout |
| Saved addresses | List, select, add, delete and recovery paths | Saved address used in the search journey | Verify natural follow-ups, address-switch behavior and one approved throwaway create/delete |
| History, reorder and tracking | Scoped history and tracking reads, reorder preview, preferences and scheduled tracking | Swiggy returned empty recent history and 17 Go To Items packs | WhatsApp history, exact real past-order pack IDs, real milestone delivery |
| Privacy, support and recovery | Privacy and support paths covered locally, including a signed help and draft journey. Some preview account changes are gated | Ten scheduled recovery wakes returned HTTP 204 | Live privacy and support journeys, measured idle expiry and final purge |
| Checkout and pilot | Checkout exercised locally with simulated providers | Checkout locked on the preview | Reviewed first-order path, Karan's first real order, then pilot gates |

The preview runs `cb44a54` with tester writes closed. Local work now answers independent cart, address and search reads in the same message, even if a provider read fails. The preview router still depends on exact wording for some actions, and its Groq fallback handles reads only.

## Shared shopping qualification

- December 16, 2026, consolidated local `main`. Disposable loopback PostgreSQL with checkout locked. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `332 passed in 129.19s (0:02:09)`. `python -m ruff check --no-cache .` → `All checks passed!`. Both web JavaScript syntax checks and Git whitespace checks exited 0. Applied migrations match `cb74348`. Hosted and live-worker qualification remain open.

- G2 passed the signed local cart-question regression. A separate interpretation of the same privacy-cleared turn can recover a cart read from an incorrect quantity-change proposal. The reply uses a fresh Swiggy cart read. Only exact agreement can lead to an action-bound confirmation. An unavailable, unresolved or conflicting interpretation produces no offer or provider write.
- December 15, 2026, disposable loopback PostgreSQL and scripted HTTP. `python -m pytest -q -p no:cacheprovider tests/test_shared_shopping.py --tb=short` → `7 passed in 9.54s`. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `292 passed in 105.29s (0:01:45)`. `python -m ruff check --no-cache .` → `All checks passed!`. `git diff --check f50b95f` exited 0.
- The signed G2 checks used scripted providers. Both interpretations use the same Groq model, so their errors could agree. The live-model G3 qualification remains open. Checkout is locked.
- December 15, 2026, G3 work in progress. The real Groq adapter returned HTTP 200 after a structured-output schema fix, but failed several ordinary requests, including the cart-quantity question. Read-only real Swiggy MCP cart and three search calls returned HTTP 200, and the cart fingerprint matched before and after. Integrated live verification did not run. The expanded filter still clears some location text and blocks further live qualification. See [.scratch/HANDOFF.md](.scratch/HANDOFF.md).
- December 16, 2026, real Groq high-reasoning smoke. GPT-OSS 120B returned one valid plan and three HTTP 400 `json_validate_failed` responses with the existing action schema. Qwen 3.8 27B correctly identified the current-quantity question as a cart read and returned HTTP 400 for a mixed read. Both returned HTTP 400 on a separate experimental intent schema for a relative change plus a product search. These diagnostic probes used synthetic messages and made no Swiggy calls. The high-reasoning configuration was reverted locally after verification. No model switch was qualified.
- December 16, 2026, GPT-OSS 120B mixed-read retry. At high reasoning and 3,072 completion tokens, the same request returned HTTP 200 and separate search and cart-read actions. Groq reported 1,969 completion tokens, above the original 1,024-token cap. The isolated shared path now uses this higher budget with high reasoning. The revised intent contract and live worker qualification remain open.
- December 16, 2026, live follow-up through the adapter at the new settings. The quantity question returned HTTP 200 with `cart_read` and 2,274 completion tokens. A request to add two packs of milk and three packs of eggs returned HTTP 200 with two `cart_set` actions, an incorrect mapping. No Swiggy call was made. The focused local suites reported `50 passed in 0.14s`, Ruff reported `All checks passed!`, and the diff whitespace check exited 0. The full database suite was not rerun because the local Docker engine was unavailable.
- December 16, 2026, standalone synthetic intent probe using the existing Groq key. GPT-OSS 120B and Qwen 3.8 27B both returned HTTP 200 and extracted an addition of two oat milks, a removal of crackers, and an egg addition conditional on free-range availability from one colloquial message. The current shared input gate returned `False` for the same message. The probe used an experimental intent schema and made no Swiggy calls.

## Decision and remaining work

Local `main` is the active source for the rebuild. The shared worker sends a system prompt and a separate shopper message to Groq, with local privacy screening and grouped intent. A signed local journey verified two item changes in one provider replacement and one final bill. A live read-only worker attempt reported a catalog false positive before Groq dispatch. The shared route remains qualification-only, and end-to-end live verification is open.

Use the existing free-tier Groq key. Keep GPT-OSS 120B at high reasoning and a 3,072 completion-token cap as the baseline. Compare Qwen 3.8 27B on the same fresh cases if needed. Select one model based on correct interpretations, invalid outputs, and latency. A paid key or second provider is outside scope.

1. **Fix private-text handling.** Replace the shopping-word allowlist with local handling of private details and send only shopping text cleared for Groq. Unfamiliar wording alone should not block a request. Ask locally when removing private text could change the meaning. Verify both ordinary-language coverage and that private details stay local.
2. **Represent shopper intent.** Let the model distinguish reads, additions, removals, final quantities, negations, conditions, and ambiguous references in one response for the whole message. Use the shopper's wording as evidence. Keep pack resolution, provider capability checks, and authorization in Python.
3. **Qualify the integrated worker.** Use fresh paraphrases, unfamiliar products, mixed requests, and privacy cases with real Groq and approved read-only Swiggy MCP. Rerun the full disposable-database suite. The separate provider probes leave end-to-end qualification open.
4. **Complete cart batching.** Apply verified changes from one shopping list together and return one final bill, with one combined confirmation when required. Verify stale-state, duplicate, and conditional cases before authorizing live writes. Checkout stays locked.

## Release evidence

- December 15 order reads at `1bbb0ca`. Signed typed order and release order tests passed (9). The integrated full-suite run remains open.

- December 15 local integration at `15f6987`. Disposable PostgreSQL and scripted providers. `python -m pytest -q -p no:cacheprovider --tb=short tests/` → `281 passed in 89.42s`. Signed conversation suite including the mixed cart proof → `34 passed in 39.01s`. Ruff, JavaScript syntax and Git whitespace checks passed.

- December 14 integration check at `3cd87d3` plus cleanup, disposable PostgreSQL and scripted providers. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `272 passed in 36.88s`. `python -m ruff check --no-cache .` → `All checks passed!`. `node --check web/connect.js` and `git diff --check cb44a54` exited 0.

| Check | Result |
|---|---|
| Local qualification at `cb44a54` | Disposable PostgreSQL and scripted providers. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `270 passed in 54.71s` in the isolated checkout. Ruff, JavaScript syntax and Git whitespace checks exited 0. |
| Render preview | `dep-dcfvdcegekts73ehqrug` live at `cb44a54`. Tester write deadline expired. |
| Public entry | Public Vercel landing, privacy and proof pages returned HTTP 200 on December 13. |
| Cart | The curly apostrophe cart message returned a complete bill on December 14. A later direct HTTP 200 read showed a 30-paise mismatch. The attempted WhatsApp edit left the original cart unchanged. The edit using the revised parser remains unverified live. |
| Swiggy reads | History HTTP 200 with zero orders. Go To Items HTTP 200 with 17 packs. |
| Preview storage and recovery | Seven additive tables applied to the approved Neon preview schema. Restricted role has row access without schema CREATE or TRUNCATE. Upstash recorded ten scheduled HTTP 204 responses, 13:00–13:45 UTC on December 14. The handler runs cleanup before replying. |

Keep checkout locked until first-order qualification. Karan places the first real order before invites. See [BUILD-TICKETS.md](BUILD-TICKETS.md) for the work order. Detailed historical evidence remains in Git, including `cabc719`.
