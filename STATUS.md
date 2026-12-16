# Grocer redesign status

**December 16, 2026 · Preview works for some journeys. Implementation and release verification are both open.**

| Shopper journey | Built | Verified live | Still open |
|---|---|---|---|
| Connect and search | Website handoff, WhatsApp ownership check, Swiggy sign-in and product search | Preview sign-in and a priced WhatsApp search | Fresh journey from the public landing, mobile and reconnect checks |
| Cart and bill | Reads, named edits, short-lived one-item references, bill checks and recovery | WhatsApp cart read. One complete bill; a later direct read did not reconcile | Broader free-form edits, approved WhatsApp edit and exact restoration, reliable full bill before checkout |
| Saved addresses | List, select, add, delete and recovery paths | Saved address used in the search journey | Verify natural follow-ups, address-switch behavior and one approved throwaway create/delete |
| History, reorder and tracking | Scoped history and tracking reads, reorder preview, preferences and scheduled tracking | Swiggy returned empty recent history and 17 Go To Items packs | WhatsApp history, exact real past-order pack IDs, real milestone delivery |
| Privacy, support and recovery | Privacy and support paths covered locally, including a signed help and draft journey. Some preview account changes are gated | Ten scheduled recovery wakes returned HTTP 204 | Live privacy and support journeys, measured idle expiry and final purge |
| Checkout and pilot | Checkout exercised locally with simulated providers | Checkout locked on the preview | Reviewed first-order path, Karan's first real order, then pilot gates |

The preview runs `cb44a54` with tester writes closed. Local work now answers independent cart, address and search reads in the same message, even if a provider read fails. The current message router still depends on exact wording for some actions, and its Groq fallback handles reads only.

## Approved replacement

The model may interpret cleared natural language freely under a system prompt. Local privacy screening controls what leaves Grocer, a typed response controls how Python receives the interpretation, and Python controls execution. Implementation is paused after this discussion. The isolated worktree retains uncommitted code and an unqualified live-worker run. See the [conversation spec](TECHNICAL-SPEC.md#model-freedom-and-application-controls) and [qualification checklist](BUILD-TICKETS.md#conversation-qualification-before-expansion).

The approved target is in [PRD-REDESIGN.md](PRD-REDESIGN.md) and [TECHNICAL-SPEC.md](TECHNICAL-SPEC.md). [BUILD-TICKETS.md](BUILD-TICKETS.md) records the dependency order. The preview table and historical checks here describe the pre-rebuild implementation. The replacement has no live verification yet.

- December 15 local baseline at b9ad5f9 plus approved documentation. Disposable PostgreSQL 16 and scripted providers. `python -m pytest -q -p no:cacheprovider --tb=short tests/` → `285 passed in 85.18s (0:01:25)`. `python -m ruff check --no-cache .` → `All checks passed!`. JavaScript syntax and Git whitespace checks exited 0.

- G1 documentation and cleanup are complete. The checked-in Instamart catalog is mapped in BUILD-TICKETS.md. The frozen synthetic holdout is in .scratch/HOLDOUT.md. Four obsolete guides for the old driver were removed.
- G2 has local signed evidence for the narrow path, including mixed reads, an exact confirmation tap with a full bill, and a scripted cart-question regression. G3 is underway and remains open. The isolated `codex/grocer-backend-shared-slice` worktree records the live probes and detailed remaining work in its `STATUS.md`.
- December 16 decision. Use the existing free-tier Groq key. GPT-OSS 120B at high reasoning with a 3,072-token cap is the baseline. GPT-OSS 120B and Qwen 3.8 27B both interpreted one colloquial synthetic request with additions, removal, and a condition using an experimental schema. The current app's input gate blocked that same message. The current app's output schema also mapped a multi-item add request to two quantity-set actions.
- Next in the isolated worktree. Replace the shopping-word allowlist with local protection for private details. Represent the shopper's intent before validating effects in Python. Qualify the full worker on fresh requests with real Groq and approved read-only Swiggy MCP. Then verify combined shopping-list changes and one final bill. Keep checkout locked and the prototype isolated.

- December 15 isolated G2 prototype, disposable PostgreSQL and scripted HTTP providers. `python -m pytest -q -p no:cacheprovider tests/` → `290 passed in 97.53s (0:01:37)`. Ruff and Git whitespace checks passed. The block above is a qualification finding outside the passing suite. No hosted verification ran.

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
