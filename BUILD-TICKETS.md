# Grocer backend build tickets

The [product requirements](PRD.md) and [technical specification](SPEC.md) govern the release. Local `main` is the active checkout. Status and proof live in [STATUS.md](STATUS.md).

## Deletion-first build order

### Cleanup-first gate — approved December 17, 2026

Complete these in order before resuming G3 or building another replacement. Preserve the unfinished G3 changes and use the previous revision and preview configuration for rollback; do not keep a second shopping route in the candidate for rollback.

1. Map and cut the old shopping entry points and their exclusive helpers. Preserve account, checkout, privacy, recovery and shared owners. Record the signed journeys intentionally broken by the cut.
2. Separate the oversized worker by responsibility without changing retained behavior or weakening shopper locking, transaction, claim and recovery guarantees. Check retained journeys and concurrency/recovery coverage.
3. Bring the verification skill and feature map into line with the local library guidance, including reproducible G3 checks and distinct local, model, read-only provider and WhatsApp evidence. Drive the mapped local features and report gaps.
4. Review the cleanup diff and record actual checks and expected failures. Only then resume the ordered build tickets below. No push, merge, deployment or live writes.

For every replacement slice: freeze signed examples and identify callers; cut its old entry points on the isolated branch; show the signed failures; implement one replacement and rerun those journeys. Delete helpers only when no remaining caller needs them. Keep the previous revision and preview configuration for rollback, not a third route in the candidate.

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| G1 | — | Remove proven-unused files and superseded instructions first. Map live callers, feature owners and provider capabilities. Freeze signed journeys and separate synthetic holdouts. | The unused Swiggy index is already gone. Every further deletion has caller evidence. Keep the full reference, unique evidence, test fixtures and applied migrations. |
| G2 | G1 | Cut the old catalog and bill entry points in the isolated branch. Compare plain Groq with a minimal typed shopping request and build the replacement in the existing worker. | Signed search, browsing follow-ups and bill requests work through one path. Model-only checks measure exact intent, provider errors and latency; privacy checks distinguish public text and locally held private data. |
| G3 | G2 | Cut the old single-pack cart edit entry points in the candidate. Prove independent validation of the intended effect; retire the routine second model call only when its replacement proves equivalent protection. | Clear add, quantity change and specific-pack removal need no tap and return the verified bill. Test adding a previously shown pack, corrections, add versus set, negation, ambiguous packs, stale state and replay. Fresh real-model cases and authorized read-only worker checks must pass before expansion. |
| G4 | G3 | Cut the rest of the old shopping entry points and finish multi-item edits, linked conditions, quote changes and whole-cart clear. | A compatible list sends one verified update and one final bill; independent siblings survive an unresolved edit. Only verified conditions proceed. A higher quote needs fresh consent; whole-cart clear requires one current tap. |
| G5 | G4 | Replace remaining redundant Connect, saved address and context routing, keeping the existing verified Connect and OAuth owners. | Signed first connection, resume and reconnect; address selection, one-shop switch, private collection and exact confirmations. Verify stock and price again after switching addresses. |
| G6 | G5 | Move history, tracking, reorder, support and privacy conversation routing into their existing owners and remove the superseded entry points. | Signed history and status, exact reorder at current stock and price without substitution, support draft without send, disconnect, expiry and final purge after uncertain payment resolves. |
| G7 | G5, G6 | Prove checkout and recovery through the integrated worker. Shorten database lock scope only where the signed concurrency and recovery cases prove it is safe. | Simulated UPI, exact tap, verified fees and cap, expiry, restart, timeout, duplicate and partial payment cases. Uncertain payment remains locked without Swiggy proof. No live checkout. |
| G8 | G4, G5, G6, G7 | Remove remaining caller-free code and contradictions in active docs. Review the integrated diff, qualify it, then merge locally into main if verified. | Full Pytest, Ruff, signed feature map, fresh holdout and separately authorized read-only provider evidence. Preserve rollback, migrations and the existing staged change in main. No push or deployment. |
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

## G1 cut map for G2

- Keep the [signed webhook](grocer_backend/app.py#L376), AddressWorker, and the shared provider/renderer methods [`_search`](grocer_backend/addresses.py#L1646), [`_lookup`](grocer_backend/addresses.py#L2539), and [`_prepare_cart`](grocer_backend/addresses.py#L2342). They have live callers in the candidate, legacy or account flows.
- Cut ordinary catalog and bill handoffs from the candidate's old [shortcuts and interpreter dispatch](grocer_backend/addresses.py#L1007) first. Keep documented account, support and checkout routes until their slices; the [existing typed reads](grocer_backend/addresses.py#L1489) are the replacement seam. Prove the frozen G2 journeys before removing shared helpers. No additional tracked file was proven dead in G1.
- The separate unseen corpus is sealed in the isolated worktree per [STATUS.md](STATUS.md). Do not tune against it; use it only for qualification. Retain any failing case as a regression after the run.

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
