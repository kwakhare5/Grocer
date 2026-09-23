# 03: Safe remove one item end-to-end

**What to build:** Enable everyday single-item remove requests (`"remove milk"`, `"remove 1 milk"`) matched directly against the current Swiggy cart. Remove the entire line when no count is given (or subtract `N`, removing the line if `N >= current`), show up to 3 inline option buttons if multiple cart lines match, preserve all remaining items, handle last-item removal using Swiggy's verified contract, re-read the cart after writing, and report **Uncertain Write** honestly on failures without blind retries.

**Blocked by:** 02: Safe add one item end-to-end.

**Status:** done (local synthetic proof; live write slice gated in Ticket 05)

- [x] **Interpretation** validates `cart_remove` with required `query`, optional positive integer `quantity` (`null` removes entire line), and rejects extra fields or invalid/fractional/non-positive quantities.
- [x] Matches against a fresh `get_cart` read without issuing unnecessary product searches; empty cart or missing item replies honestly with zero writes.
- [x] Multiple matching cart lines show up to 3 inline buttons (`cr_` prefix, 10-minute expiry, one-use, snapshot-bound, allowed sender only); tapping executes that exact removal and sends the full untruncated grounded cart reply.
- [x] Preserves every remaining item; refuses to write if any retained item lacks required write identifiers; handles last-item removal per the verified contract recorded in ticket 01.
- [x] Failed write, timeout, malformed response, or failed post-write `get_cart` returns an **Uncertain Write** reply with zero blind retry and never reports success.
- [x] Synthetic tests (disposable local PostgreSQL + boundary fakes) and targeted Ruff pass.
