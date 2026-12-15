# Grocer redesign status

**December 15, 2026 · Preview works for some journeys. Implementation and release verification are both open.**

| Shopper journey | Built | Verified live | Still open |
|---|---|---|---|
| Connect and search | Website handoff, WhatsApp ownership check, Swiggy sign-in and product search | Preview sign-in and a priced WhatsApp search | Fresh journey from the public landing, mobile and reconnect checks |
| Cart and bill | Reads, named edits, short-lived one-item references, bill checks and recovery | WhatsApp cart read. One complete bill; a later direct read did not reconcile | Broader free-form edits, approved WhatsApp edit and exact restoration, reliable full bill before checkout |
| Saved addresses | List, select, add, delete and recovery paths | Saved address used in the search journey | Verify natural follow-ups, address-switch behavior and one approved throwaway create/delete |
| History, reorder and tracking | Scoped history and tracking reads, reorder preview, preferences and scheduled tracking | Swiggy returned empty recent history and 17 Go To Items packs | WhatsApp history, exact real past-order pack IDs, real milestone delivery |
| Privacy, support and recovery | Privacy and support paths covered locally, including a signed help and draft journey. Some preview account changes are gated | Ten scheduled recovery wakes returned HTTP 204 | Live privacy and support journeys, measured idle expiry and final purge |
| Checkout and pilot | Checkout exercised locally with simulated providers | Checkout locked on the preview | Reviewed first-order path, Karan's first real order, then pilot gates |

The preview runs `cb44a54` with tester writes closed. Local work now answers independent cart, address and search reads in the same message, even if a provider read fails. The preview router still depends on exact wording for some actions, and its Groq fallback handles reads only.

## Isolated backend qualification

- G2 passed the signed local cart-question regression. A separate interpretation of the same privacy-cleared turn can recover a cart read from an incorrect quantity-change proposal. The reply uses a fresh Swiggy cart read. Only exact agreement can lead to an action-bound confirmation. An unavailable, unresolved or conflicting interpretation produces no offer or provider write.
- December 15, 2026, disposable loopback PostgreSQL and scripted HTTP. `python -m pytest -q -p no:cacheprovider tests/test_shared_shopping.py --tb=short` → `7 passed in 9.54s`. `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `292 passed in 105.29s (0:01:45)`. `python -m ruff check --no-cache .` → `All checks passed!`. `git diff --check f50b95f` exited 0.
- Qualification uses scripted providers. Both interpretations use the same Groq model, so their errors could agree. The separately authorized real-model holdout (G3) remains open. Keep this branch isolated and checkout locked.

**Next work:** Extend the shared route to support and broader shopping requests. Keep model-driven mutations behind explicit grounding and write checks. Continue the approved [conversation spec](TECHNICAL-SPEC.md#whole-project-conversation) and [ordered tickets](BUILD-TICKETS.md#next-build-wave). Routine verification goes through the agent. Use a dedicated approved WhatsApp test identity when available and record the missing capability when live proof is blocked.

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
