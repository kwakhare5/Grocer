# 05: Two-step Reorder Preview and button-confirmed cart add

**What to build:** Enable shoppers to say *"reorder my last order"* and first get a read-only **Reorder Preview** (zero cart writes) checking up to **3 items** from the most recent order against live stock and current prices (matching Part 1's cap and staying safely inside Telegram webhook timeouts). Mark unavailable/out-of-stock/ambiguous items honestly (never guessing variants), note clearly if the order had more than 3 items, and only add clear available items in **one** batched `update_cart` call after the shopper taps a fresh inline `ro_` confirmation button (text `"yes"` never adds).

**Blocked by:** 02: Saved addresses & in-memory Active Address, 03: Read-only order history (latest 1–3 orders).

**Status:** done (local synthetic proof; live check gated in Ticket 07)

- [x] **Interpretation** routes *"reorder my last order"* to `reorder_preview` (read-only preview; never treated as an automatic cart write).
- [x] Preview reads latest order via `get_orders`, caps checks at **3 items** (honestly warning if the order had more), and checks live stock/prices via `search_products` using the **Active Address** (or default/only/selected address) with **zero** `update_cart` calls.
- [x] Preview clearly lists available items (current price/pack), unavailable/out-of-stock items, and ambiguous multi-match items (skipped rather than guessed).
- [x] Typing `"yes"` never triggers a reorder write; only a valid one-use, 10-minute, snapshot-bound `ro_` button tap (allowed sender only, routed as a normal message) dispatches **one** batched `update_cart` call preserving existing cart items and checking `maxQuantity`.
- [x] Reorder confirmation re-reads the live cart and returns the full verified cart and bill; any failed write or failed post-write read returns an **Uncertain Write** reply with zero blind retries.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
