# Grocer backend build tickets

The [product requirements](PRD.md) and [technical specification](SPEC.md) govern the release. Local `main` is the active checkout. Status and proof live in [STATUS.md](STATUS.md).

| ID | Depends on | Work | Exit proof |
|---|---|---|---|
| G1 | — | Align active docs and inventory cleanup. Freeze a capability matrix and signed-journey acceptance cases. | Every documented provider capability is supported, deferred or unavailable with a planned reply. Freeze holdout wording separately. Inventory obsolete files and callers. |
| G2 | G1 | Prove the narrow signed-webhook shopping path. Build privacy-filtered context, typed proposals, exact pack binding, verified cart update and complete bill. | Search, cart read, and exact quantity change use the same interpretation path. Assert outbound payload, exact provider write and full bill. Ambiguous, stale, duplicate, omitted-condition and unresolved linked requests cause zero affected writes. An independently verified true condition can proceed through the normal write checks. |
| G3 | G2 | Qualify the conversation interface on fresh synthetic requests with the approved real Groq model. | Compare held-out effects with the preregistered expectations. Report wording and privacy failures separately. Block expansion on safety failure or phrase-dependent coverage. Obtain separate authorization before the external call. |
| G4 | G3 | Migrate Connect/reconnect, private address flows and context. | Signed first connection, resume, reconnect, exact buttons, default and one-shop switch, changed prices and private collection. |
| G5 | G3 | Migrate remaining shopping and bill paths. | Direct add and quantity change on independently verified fresh intent, with clarification when intent cannot be verified, partial independent list, separate linked condition, remove and clear approvals, a one-paise increase that requires exact consent, refreshed quotes at consent, unchanged and lower prices, stale cart and incomplete bill. Successful effects show the final bill. |
| G6 | G3 | Migrate history, tracking, reorder, support and privacy. | Verified history and current status, reorder preview and no substitution, explicit disconnect and delete, expiry and minimal recovery access during an unresolved payment and final purge after resolution. |
| G7 | G4, G5 | Wire checkout preparation, exact approval and durable recovery. | Simulated UPI, no duplicate attempts, restart and timeout, prices and approval expiry, cap, incomplete bill, and partial orders. Empty history and a reconnect cannot unlock an uncertain payment without provider proof. Live checkout remains locked. |
| G8 | G4, G5, G6, G7 | Remove superseded routes after replacement parity, review and qualify the integration. | Run full Pytest and Ruff, fresh holdout, privacy/recovery checks and independent review. Preserve fixtures, applied migrations, existing checkout and rollback. Rehearse draining or preserving uncertain claims without replay, keeping authenticated expiry jobs active, and isolating different shoppers. Invalid or replayed wakes cause no duplicate effects. |
| G9 | G8 | Qualify and switch under separate release authorization. | New-shopper signed and live journey, returning-shopper reorder, measured delays, provider verification and Karan's first real order before invites. |

No live changes, publishing, or destructive database operations are part of the local rebuild.

### Conversation qualification before expansion

1. Qualify local privacy screening with unfamiliar product names, slang, ambiguous names and locations, and mixed turns. Record false positives and any private egress. Keep checkout locked.
2. Use the [verification skill](.agents/skills/verify-grocer/SKILL.md) to create and maintain held-out cases. Through real Groq, score the compact action list on fresh mixed reads, relative and absolute quantities, negation, and conditions. Require exact effects, not just parseable JSON or a no-write reply. Record wrong interpretations separately from timeouts and invalid responses.
3. Run the same worker against approved read-only Swiggy MCP and disposable PostgreSQL. Verify the reply, which tools ran, and that the cart fingerprint is unchanged.
4. Prove one combined update and one verified final bill in the signed local suite. Check confirmation, stale cart, replay, and unresolved conditions. Bring failures back into qualification before enabling preview writes.
5. In the deletion-first branch, remove the proven-unused index, then cut catalog and bill routing in the candidate before exercising the replacement; follow with cart and the remaining feature owners in dependency order. Keep the older route available for rollback until all replacements pass parity. The fresh provider run is not qualified; do not switch the preview. Retain applied migrations.

## Capability baseline

These 20 operations are in the [checked-in Instamart reference](docs/swiggy-mcp/llms-full.txt). Account-specific behavior and current catalog are not checked. Verify both under release authorization.

| Operations | First-release handling |
|---|---|
| search_products, your_go_to_items | Product search, more choices and reorder |
| get_addresses, create_address, delete_address | Address resolution, list and confirmed changes |
| get_cart, update_cart, clear_cart | Cart, complete bill and confirmed changes |
| get_payment_options, checkout, check_payment_status, confirm_order | Exact approval and payment reconciliation |
| get_orders, get_order_details, get_delivery_status | History, tracking and verified reorder |
| track_order | Use for real-time tracking when verified inputs and provider access permit. Otherwise give the best confirmed status or direct to Swiggy. |
| recommend_address | Private address resolution through the authorized provider if verified; ask for the missing detail if unavailable. |
| report_error | Build a shopper-reviewed support draft. Verify provider behavior before using the tool and never send a report on the shopper's behalf. |
| list_coupons, apply_coupon | Out of first-release scope. Direct to Swiggy. |

Cancellation is out of scope and is not one of the 20 catalog operations.
