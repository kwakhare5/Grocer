# 02: Multi-item cart add (up to 3 items)

**What to build:** Enable everyday multi-item add requests (such as *"add milk and bread"* or *"add 2 Amul Taaza 1L and 1 brown bread"*, up to 3 items per message) end-to-end. Read the live cart once, look up each requested item, apply all clear in-stock items together in **one** batched `update_cart` call (preserving existing items and checking `maxQuantity` after summing duplicate variants), re-read the live cart, show independently usable inline buttons (`ca_`) for any unclear items, report honest notes for unavailable/out-of-stock items, and stop with an **Uncertain Write** (no blind retry, no follow-up write buttons) if the write or post-write read fails.

**Blocked by:** None (can start immediately; `update_cart` and `search_products` schemas are already verified in `STATUS.md`).

**Status:** done (local synthetic proof; live multi-item check gated in Ticket 04)

- [x] **Interpretation** supports 1–3 items for `cart_add` (defaulting omitted per-item quantities to `1`), keeps single-item Phase 4 behavior working, routes 4+ items to **Clarification** asking to split, rejects invalid/fractional/zero/negative per-item quantities, and refuses mixed intents (`add + remove`, `add + clear`, `add + checkout`) with zero writes.
- [x] In-memory cart-choice storage expires tokens independently after 10 minutes without overwriting still-valid buttons from other items in the same message; tapping one unclear item's button leaves other unclear items' buttons valid and re-reads the live cart before updating so both edits stick.
- [x] Read-before-write calls fresh `get_cart` once and refuses the entire batch if any existing cart item lacks required write identifiers.
- [x] Clear in-stock matches are summed when two items resolve to the same `spinId`, validated against `maxQuantity`, and sent in **one** batched `update_cart` call preserving all existing cart items.
- [x] Partial results apply clear items right away, show clearly labeled `ca_` buttons (up to 3 options per unclear item, `callback_data` within 64 bytes) for ambiguous items, and note unavailable/out-of-stock items honestly.
- [x] Reply includes a concise grounded per-item status summary plus the full untruncated verified cart and bill from a fresh post-write `get_cart`.
- [x] Failed write, timeout, malformed response, or failed post-write `get_cart` returns an **Uncertain Write** reply with zero blind retries and omits follow-up write buttons.
- [x] Existing single-item add/remove/clear tests and new multi-item synthetic tests (disposable PostgreSQL + boundary fakes) plus targeted Ruff pass locally.
