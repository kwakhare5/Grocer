# 03: Multi-item cart remove (up to 3 items)

**What to build:** Enable everyday multi-item remove requests (such as *"remove milk and bread"* or *"remove 1 milk and eggs"*, up to 3 items per message) end-to-end. Match each requested item directly against the live cart, combine all unambiguous removals into **one** batched `update_cart` call (using `items: []` if all items are removed), preserve unaffected items, show independently usable inline buttons (`cr_`) for ambiguous cart lines, report honest notes for missing items, and handle any write or post-write read failure as an **Uncertain Write** with zero blind retries.

**Blocked by:** 02: Multi-item cart add (up to 3 items).

**Status:** done (local synthetic proof; live multi-item check gated in Ticket 04)

- [x] **Interpretation** supports 1–3 items for `cart_remove` (`null` quantity removes the whole line; positive integer reduces that line's count), keeps single-item remove working, routes 4+ items to **Clarification**, and rejects invalid quantities and mixed intents with zero writes.
- [x] Read-before-write calls fresh `get_cart` once and refuses the entire batch if any existing cart item lacks required write identifiers.
- [x] Unambiguous removals targeting the same `spinId` are summed cleanly before computing the remaining count; all valid removals dispatch in **one** batched `update_cart` call preserving unaffected items (sending `items: []` when the cart becomes empty).
- [x] Partial results remove valid matched items, show independently usable `cr_` buttons (up to 3 matching lines per unclear item) for ambiguous items, and report missing items honestly (zero writes if nothing matches or cart is empty).
- [x] Reply includes a concise grounded per-item status summary plus the full untruncated verified cart and bill from a fresh post-write `get_cart`.
- [x] Failed write, timeout, malformed response, or failed post-write `get_cart` returns an **Uncertain Write** reply with zero blind retries and omits follow-up write buttons.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
