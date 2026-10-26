# 02: Saved addresses & in-memory Active Address

**What to build:** Enable shoppers to say *"show my addresses"* or *"change delivery address"*, see their saved Swiggy addresses as inline `sa_` buttons, and tap one to set their **Active Address** in memory for later lookups, single/multi-item cart adds, and reorder previews. Keep it alive across routine hourly token refreshes, clear it on disconnect, reconnect, or restart, never edit/create/delete Swiggy addresses, never store addresses in the database, never send addresses to Groq, and never auto-clear the cart if a store mismatch occurs.

**Blocked by:** 01: Temporary read-only Part 2 reply-shape probe.

**Status:** done (local synthetic proof; live check gated in Ticket 07)

- [x] **Interpretation** adds `address_list` (zero extra fields) and keeps create/edit/delete address requests in `write_blocked`.
- [x] `"show my addresses"` fetches `get_addresses` live and displays inline `sa_` buttons (10-minute expiry, one-use, snapshot-bound, allowed sender only, routed as a normal message, reusing the existing per-group button timers).
- [x] Tapping an `sa_` button sets the in-memory **Active Address** without modifying Swiggy's account default or auto-clearing the cart; subsequent searches, `add`, `add_many`, and reorder previews verify it is still in `get_addresses` and reuse it (leaving `remove`/`clear` address-less).
- [x] Routine hourly token refresh preserves the **Active Address**; disconnecting (`d_` callback), reconnecting a Swiggy account, restarting, or Swiggy removing that address falls back cleanly to Swiggy's default or asks again.
- [x] Empty address list, failed read, expired connection, and rate limits return distinct honest replies.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
