# 03: Complete in-memory wipe on disconnect and reconnect

**What to build:** Ensure confirmed `/disconnect` and Swiggy account reconnect immediately cancel active timers and clear all in-memory shopping/session state in addition to the **Active Address** and database row, while keeping failure and replay handling visible and safe.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] The shopping coordinator provides a single reset operation that cancels active address and cart-action timers and clears pending choices, cart choices, cart timers, **Active Address**, and the Swiggy MCP session cache.
- [x] Confirmed `/disconnect` invokes the reset only when deleting the **Confirmed Connection** succeeds; failed database deletes, stale tokens, replays, and wrong senders leave state intact and show an honest error response.
- [x] Saving a new **Confirmed Connection** on reconnect also invokes the reset so prior in-memory choices and session metadata never carry over.
- [x] Synthetic tests against disposable local PostgreSQL verify full in-memory wipe on confirmed disconnect and reconnect, visible failure on refused delete, and replay/wrong-sender rejection.
- [x] Targeted pytest and Ruff pass.
