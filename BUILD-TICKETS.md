# Grocer backend build tickets

The [product requirements](PRD.md) and [technical specification](SPEC.md) govern the release. Use one working branch, `grocer-cleanup-ai-proof`, for this work. Status and proof live in [STATUS.md](STATUS.md).

## Complete rebuild — approved December 17, 2026

Karan approved one complete cut of the old application, not slice-by-slice deletion. This sequence supersedes the older cleanup and build sequences below. The cut is one step; the rebuild has verifiable milestones, not parallel old/new production routes.

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| R1 | — | Finalize the full application cut manifest and new foundation; identify protected history, provider interfaces, data and applied migrations. | Exact file scope and local test environment reviewed; no database, hosted or account changes. |
| R2 | R1 | Remove the old application implementation in one planned cut and start the new app and verification foundation. | One clean implementation, no retained old application route; app can start locally and the verification skill can launch, diagnose, drive and clean up. |
| R3 | R2 | Rebuild Connect, OAuth, signed WhatsApp intake, ordered work and ordinary conversation. | Synthetic shopper connects and sends a signed request; duplicate events do not repeat effects. |
| R4 | R3 | Rebuild shopping, saved addresses, cart, full bills and consent using the one-model target. | Local user journeys verify exact effects, privacy, ambiguous requests, quotes and replay; no real writes. |
| R5 | R3 | Rebuild history, delivery, reorder, support and privacy. | Local journeys verify current provider facts, no silent substitutions, consent and recovery-only privacy access. |
| R6 | R4, R5 | Rebuild locked checkout and uncertain-payment recovery. | Simulated exact-tap approval, cap, expiry, restart, duplicate, partial and uncertain-payment checks; no live checkout. |
| R7 | R4, R5, R6 | Recreate and maintain the complete verification skill using the library workflows. | Every mapped feature driven locally with retained evidence; failures classified honestly, no weakened checks. |
| R8 | R7 | Prepare and freeze the AI comparison and qualification plan. | Unseen case mix, expected effects, scoring, digest, call budget, token/cost and latency accounting ready for separate authorization. |
| R9 | R8 and separate live authorization | Run staged Groq and read-only Swiggy qualification, then review. | Report results against [SPEC.md](SPEC.md#complete-rebuild--approved-december-17-2026); no real writes or Meta sends; stop before release approval. |

The verification boundaries proposed for approval are the signed WhatsApp webhook and local website/Connect paths, using disposable PostgreSQL and scripted external providers; provider qualification is separate. These check integrated behavior but do not prove real provider reliability or WhatsApp delivery.

## Deletion-first build order

The historical C, V and G sequences below describe the previous plan. Do not execute them as the current rebuild plan.

### Cleanup and AI qualification gate — approved December 17, 2026

Complete these in order before resuming G3 or the product build. Preserve unfinished G3 work and the previous revision and preview configuration for rollback; do not keep a second shopping route for rollback. Isolated worktree branches may be merged into `grocer-cleanup-ai-proof`, never into `main` as part of this work. No push of work, deployment, live writes or paid usage.

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| C1 | — | Map old entry points, helpers, prompts, response contracts, shared callers and persisted-session dependencies. | Caller-backed keep/cut inventory; identify intentionally broken journeys and data or migration risks before deletion. |
| C2 | C1 | Remove confirmed obsolete code and split worker responsibilities where useful. Preserve account, checkout, privacy, recovery, locking, claims and stored state. | Reviewed diff; signed retained-journey and recovery checks; intentional failures recorded. Do not discard persisted state without separate authorization. |
| C3 | C2 | Prepare an evaluation-only one-call candidate and a reproducible comparison to the current two-call behavior; do not bypass production write safeguards. | Same inputs and scoring for both variants; per-call and full-turn timings, usage and cost accounting; local safety and privacy regressions. |
| C4 | C3 | Freeze a staged synthetic case mix, expected effects, scoring, corpus digest, call budget and prerequisites. Keep the final 100-case holdout unseen. | Present these details for separate live-provider authorization; no live calls before approval. |
| C5 | C4 and live authorization | Evaluate with real Groq and read-only Swiggy MCP at safe pacing and on the existing free tier. | Meet or report against the thresholds in [SPEC.md](SPEC.md#acceptance-and-cutover); distinguish local effects, live provider reads and actual WhatsApp delivery. Record raw results and limitations. |
| C6 | C5 | Review cleanup and evaluation; report the decision to Karan. | Stop before G3 and further product build until results are reviewed. No deployment or live writes. |

### Verification rebuild — proposed December 17, 2026

Karan requested a complete re-evaluation of project verification. This addition awaits approval before implementation; keep the existing cleanup and live-provider gates.

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| V1 | Approval | Inventory actual user-facing routes, existing tests, feature maps and verification helpers using the library's creation and maintenance workflows. | Source-backed map and failure classification; distinguish product gaps from stale expectations and harness defects. |
| V2 | V1 | Rebuild the local verification skill and helpers as needed without weakening existing tests or changing product behavior. | Clear launch, Doctor, drive, evidence and cleanup instructions; each mapped feature has a real user-path recipe and observable outcomes. |
| V3 | V2 | Exercise every mapped local feature with disposable data, retain evidence and clean up run-owned resources. | Report each pass, failure or blocked prerequisite; independently review the changes. No claim of live-provider or WhatsApp proof from local fixtures. |
| V4 | V3 | Reconcile unresolved product and verification failures with C1–C6. | Updated ordered plan for approved fixes and separately authorized real-provider qualification. |

For every replacement slice: freeze signed examples and identify callers; cut its old entry points on the working branch; show the signed failures; implement one replacement and rerun those journeys. Delete helpers only when no remaining caller or persisted state needs them. Keep the previous revision and preview configuration for rollback, not a third route in the candidate.

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| G1 | — | Remove proven-unused files and superseded instructions first. Map live callers, feature owners and provider capabilities. Freeze signed journeys and separate synthetic holdouts. | The unused Swiggy index is already gone. Every further deletion has caller evidence. Keep the full reference, unique evidence, test fixtures and applied migrations. |
| G2 | G1 | Cut the old catalog and bill entry points on the working branch. Compare plain Groq with a minimal typed shopping request and build the replacement in the existing worker. | Signed search, browsing follow-ups and bill requests work through one path. Model-only checks measure exact intent, provider errors and latency; privacy checks distinguish public text and locally held private data. |
| G3 | G2 | Cut the old single-pack cart edit entry points in the candidate. Prove independent validation of the intended effect; retire the routine second model call only when its replacement proves equivalent protection. | Clear add, quantity change and specific-pack removal need no tap and return the verified bill. Test adding a previously shown pack, corrections, add versus set, negation, ambiguous packs, stale state and replay. Fresh real-model cases and authorized read-only worker checks must pass before expansion. |
| G4 | G3 | Cut the rest of the old shopping entry points and finish multi-item edits, linked conditions, quote changes and whole-cart clear. | A compatible list sends one verified update and one final bill; independent siblings survive an unresolved edit. Only verified conditions proceed. A higher quote needs fresh consent; whole-cart clear requires one current tap. |
| G5 | G4 | Replace remaining redundant Connect, saved address and context routing, keeping the existing verified Connect and OAuth owners. | Signed first connection, resume and reconnect; address selection, one-shop switch, private collection and exact confirmations. Verify stock and price again after switching addresses. |
| G6 | G5 | Move history, tracking, reorder, support and privacy conversation routing into their existing owners and remove the superseded entry points. | Signed history and status, exact reorder at current stock and price without substitution, support draft without send, disconnect, expiry and final purge after uncertain payment resolves. |
| G7 | G5, G6 | Prove checkout and recovery through the integrated worker. Shorten database lock scope only where the signed concurrency and recovery cases prove it is safe. | Simulated UPI, exact tap, verified fees and cap, expiry, restart, timeout, duplicate and partial payment cases. Uncertain payment remains locked without Swiggy proof. No live checkout. |
| G8 | G4, G5, G6, G7 | Remove remaining caller-free code and contradictions in active docs. Review and qualify the integrated diff on the single working branch. | Full Pytest, Ruff, signed feature map, fresh holdout and separately authorized read-only provider evidence. Preserve rollback and migrations. No merge, push or deployment without authorization. |
| G9 | G8 | Review and switch under separate release authorization. | New-shopper live journey, returning-shopper reorder, measured delays and Karan's first real order before invites. |

Use the [verification skill](.agents/skills/verify-grocer/SKILL.md) for signed and real-provider checks. Score exact effects and safe independent replies, not valid JSON or no-write replies alone. An authorized live worker check uses disposable loopback PostgreSQL, no Swiggy writes, no Meta sends, and matching cart fingerprints before and after. No live changes, publishing, or destructive database operations are part of this build.

## G1 signed acceptance cases

Use synthetic shoppers and provider responses. These expected outcomes are frozen before changing routing. Exercise the signed WhatsApp webhook and assert the reply, exact provider calls, and final state. These are acceptance cases, not claims that the new route passes today.

| Slice | Shopper journey | Required evidence |
|---|---|---|
| G2 | Ask for milk and the bill together with a saved address; ask for more choices after the reply. | One normal interpretation for the mixed read. Exact search at the selected address, matching provider bill in the same reply, and follow-up choices from the same search. No write. |
| G2 | Ask for two products without selecting an address, then pick one saved address. | Preserve both searches; no search before address selection when no default or sole address exists. Both exact searches resume without repeating the products. |
| G2 | A public search comes alongside a private contact detail, or an independent bill alongside a failed catalog lookup. | No private egress. If the public clause is safely cleared, do only that search. Show a verified independent bill despite the search failure. |
| G3 | Add one exact previously shown pack; change an existing pack from two to four; remove a named pack. | Each clear edit needs no tap, verifies the exact pack and quote, and returns one final bill. Replay causes no second mutation. |
| G3 | Correct an add to a final quantity; ask how many packs are already there; refer to a stale or ambiguous pack. | Only the corrected effect can proceed. A question only reads. Stale or ambiguous targets get a focused question and no write. |
| G4 | Ask for multiple changes including an unverified condition and a separate, clear request. | Only verified effects run. Batch compatible changes once, show one final bill, and explain the unresolved sibling. |
| G4 | A selected quote rises by one paise, or the shopper asks to empty the whole cart. | No affected write before one current, exact tap. Changed state invalidates the old tap. Unchanged or lower quotes do not add a tap to a routine edit. |
| G5–G7 | Reconnect, resume, switch addresses, reorder an exact prior pack, and exercise privacy and simulated payment recovery. | Preserve the existing signed feature journeys and add parity checks at each cut. No substitution, repeated payment, private egress or live checkout. |

## Current cleanup map

- Keep the [signed webhook](grocer_backend/app.py#L376), AddressWorker, and shared provider methods [`_search`](grocer_backend/addresses.py#L1436), [`_lookup`](grocer_backend/addresses.py#L1902), and [`_prepare_cart`](grocer_backend/addresses.py#L1785). They still serve shopping, account or recovery flows.
- The ordinary legacy shopping dispatch has already been cut. The remaining non-shared rejection and interpreter still serve reachable paths; remove them only after their account, order and recovery callers have replacements. No additional whole file or persisted-session field has been proven safe to delete.
- The [non-shared router](grocer_backend/addresses.py#L767) retains account, order and claim-recovery paths; its [retired-request classifier](grocer_backend/addresses.py#L182) is still called. The [account/order prompt and plan](grocer_backend/conversation_interpreter.py#L61) and [shared shopping contracts](grocer_backend/shared_shopping.py#L19) are live; the [shared interpreter](grocer_backend/conversation_interpreter.py#L140) and its conditional second call also remain active.
- Encrypted [session fields](grocer_backend/addresses.py#L271), including old cart and search fields and address-recheck state, can still be loaded or preserved. Do not remove them without an approved persisted-data policy. Claims, locking and [cart recovery](grocer_backend/addresses.py#L1785) must remain intact. The writes-disabled recovery transition has a signed local regression; other recovery and checkout coverage gaps remain in [STATUS.md](STATUS.md).
- Previously frozen corpora and their exposure are historical evidence in [STATUS.md](STATUS.md), not automatically eligible for the new 100-case qualification. Keep unused sealed cases unopened until separately authorized.

## Capability baseline

All 20 tool headings in the [checked-in Instamart reference](docs/swiggy-mcp/llms-full.txt) are accounted for below. The first 15 have provider call sites in the repo; that is not fresh live proof. Account-specific availability is not checked.

| Operations | Current implementation and first-release handling |
|---|---|
| search_products, your_go_to_items | Local provider calls for catalog and go-to packs. Prove listing, browsing and exact pack selection through the replacement. |
| get_addresses, create_address, delete_address | List/select saved addresses; writes have confirmed paths and are gated. Preserve private collection and exact confirmation. |
| get_cart, update_cart, clear_cart | Provider-backed cart and bill with guarded writes. Candidate still needs a tap for routine edits; target is direct unambiguous specific-pack changes and one tap for the whole cart. |
| get_payment_options, checkout, check_payment_status, confirm_order | Provider calls exist. Checkout is locked in the build; exercise exact approval and payment recovery only through simulation. |
| get_orders, get_order_details, get_delivery_status | Provider-backed history, order detail and delivery status. Reorder verifies current pack and price. |
| track_order | No caller under this tool name. Use the verified delivery-status route, or direct the shopper to Swiggy for real-time tracking. |
| recommend_address | No caller. Ask for missing private address fields locally; direct the shopper to Swiggy if Grocer cannot resolve them. |
| report_error | No provider call. Offer a local, shopper-reviewed draft the shopper can copy into Swiggy Help. Never submit it for them. |
| list_coupons, apply_coupon | No provider calls; not in the first release. Grocer's support handler directs the shopper to Swiggy. |

Cancellation is out of scope and is not one of the 20 catalog operations.
