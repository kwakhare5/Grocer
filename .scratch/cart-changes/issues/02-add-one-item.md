# 02: Safe add one item end-to-end

**What to build:** Enable everyday single-item add requests (`"add milk"`, `"add 2 Amul Taaza 1L"`) from chat through verified cart update using the real Swiggy schema recorded in ticket 01. Default omitted quantities to `1`, increment existing cart lines, auto-add only on one unambiguous in-stock match, show up to 3 inline option buttons (name, pack size, price) when multiple variants match, preserve all existing cart items via read-before-write, re-read the cart after writing to display the full untruncated bill, and treat failed/timed-out writes or post-write reads as an **Uncertain Write** without blind retries.

**Blocked by:** 01: Temporary read-only cart-write capability probe.

**Status:** done (local synthetic proof; live write slice gated in Ticket 05)

- [x] Read-only Swiggy helpers continue rejecting all write tools; explicit write call path allowlists only `update_cart` (and later `clear_cart`), preserves 1.0s serial spacing, and never auto-retries on `429`, `-32000`, timeout, or server errors.
- [x] **Interpretation** validates `cart_add` with required `query`, optional positive integer `quantity` (`null` defaults to `1`), and rejects extra fields, non-positive/fractional quantities, and multi-item/checkout/order/account write requests.
- [x] Ambiguous add requests show up to 3 in-stock inline buttons (`ca_` prefix, 10-minute expiry, one-use, snapshot-bound, allowed sender only); tapping adds that exact variant and sends the full untruncated grounded cart reply as a normal message (bypassing the 200-char `a_` alert cap).
- [x] Read-before-write calls fresh `get_cart`, refuses to write if any existing item lacks required write identifiers or if `existing_qty + add_qty` exceeds returned `maxQuantity`, and preserves every existing cart line.
- [x] Out-of-stock/no-match searches and invalid quantities cause zero Swiggy writes.
- [x] Reuses existing address selection only if ticket 01 confirms `update_cart` accepts or requires an address ID; address/store mismatch stops honestly without auto-clearing the cart.
- [x] Failed write, timeout, malformed response, or failed post-write `get_cart` returns an honest **Uncertain Write** reply with zero blind retry and never reports success.
- [x] Synthetic tests (disposable local PostgreSQL + boundary fakes) and targeted Ruff pass.
