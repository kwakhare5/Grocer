# Grocer backend build tickets

The [product requirements](PRD.md) and [technical specification](SPEC.md) govern the release. Local `main` is the active checkout. Status and proof live in [STATUS.md](STATUS.md).

## Deletion-first build order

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

## Capability baseline

These 20 operations are in the [checked-in Instamart reference](docs/swiggy-mcp/llms-full.txt). Account-specific behavior and current catalog are not checked. Verify both under release authorization.

| Operations | First-release handling |
|---|---|
| search_products, your_go_to_items | Product search, more choices and reorder |
| get_addresses, create_address, delete_address | Address resolution, list and confirmed changes |
| get_cart, update_cart, clear_cart | Cart and complete bill; direct unambiguous single-pack edit, one tap to clear the whole cart |
| get_payment_options, checkout, check_payment_status, confirm_order | Exact approval and payment reconciliation |
| get_orders, get_order_details, get_delivery_status | History, tracking and verified reorder |
| track_order | Use for real-time tracking when verified inputs and provider access permit. Otherwise give the best confirmed status or direct to Swiggy. |
| recommend_address | Private address resolution through the authorized provider if verified; ask for the missing detail if unavailable. |
| report_error | Build a shopper-reviewed support draft. Verify provider behavior before using the tool and never send a report on the shopper's behalf. |
| list_coupons, apply_coupon | Out of first-release scope. Direct to Swiggy. |

Cancellation is out of scope and is not one of the 20 catalog operations.
