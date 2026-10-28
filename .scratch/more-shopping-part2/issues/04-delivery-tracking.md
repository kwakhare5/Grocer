# 04: Read-only delivery tracking

**What to build:** Enable shoppers to ask *"track my order"* or *"where is my delivery?"* to check verified live status for an active delivery. Automatically read status when exactly one active order exists, show inline `to_` buttons when multiple active orders exist, reply honestly when no delivery is active (optionally noting the latest order's status), and never invent missing ETAs or rider details.

**Blocked by:** 01: Temporary read-only Part 2 reply-shape probe, 03: Read-only order history (latest 1–3 orders).

**Status:** done (local synthetic proof; live check gated in Ticket 07)

- [x] Read-only Swiggy client allowlists `get_delivery_status` (and `track_order` only when Ticket 01 confirms coordinates are available and it provides verified status), and tool-result parsing recognizes their verified envelope shapes.
- [x] **Interpretation** adds `order_track` (zero extra fields).
- [x] Zero active orders returns an honest *"no active delivery"* reply (with verified latest order status if available) and never fabricates live tracking.
- [x] One active order fetches verified status directly; two or more active orders show one-use, 10-minute, snapshot-bound inline `to_` buttons (routed as normal messages) and fetch status on tap.
- [x] Missing ETA, rider, or status fields are reported honestly rather than invented; expired/wrong-sender/replayed button taps are rejected cleanly.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
