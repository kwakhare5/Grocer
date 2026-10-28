# 03: Read-only order history (latest 1–3 orders)

**What to build:** Enable shoppers to ask *"show my orders"* or *"what was my last order?"* and see their latest 1–3 past orders fetched live from Swiggy using only verified fields recorded in Ticket 01. Keep empty history clearly distinct from failed reads, store zero order snapshots in the database, and never send order data or personal address/phone lines to Groq or Telegram.

**Blocked by:** 01: Temporary read-only Part 2 reply-shape probe.

**Status:** done (local synthetic proof; live check gated in Ticket 07)

- [x] Read-only Swiggy client allowlists `get_orders` and tool-result parsing recognizes its verified envelope shape (from Ticket 01), while continuing to reject `create_address`, `delete_address`, `report_error`, and all checkout/payment tools.
- [x] **Interpretation** adds `order_history` (zero extra fields).
- [x] `"show my orders"` displays at most the latest 1–3 orders strictly from verified returned fields (no invented totals, dates, or statuses; no personal address/phone/name leaked).
- [x] Empty history, Swiggy errors, expired connection, and rate limits return distinct honest replies.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
