# 03: Universal Cancel buttons and starter quick-action buttons

**What to build:** Every confirmation prompt (disconnect, **Cart Clear**, **Checkout Review**) shows a `Cancel` button beside the confirm button that safely cancels the pending in-memory request with zero Swiggy writes, and post-connect, **Chat Help**, **Blocked Write**, and **Unsupported Read** replies show compact `Cart`, `Addresses`, and `Orders` buttons that route directly without calling Groq.

**Blocked by:** 01: Formatting, header bugs, and short copy.

**Status:** ready-for-agent

- [ ] Disconnect, **Cart Clear**, and **Checkout Review** each show a `Cancel` button beside their confirm button.
- [ ] Tapping `Cancel` clears the pending in-memory request, replies with a 1-line cancellation message, and triggers zero Swiggy writes or database deletes.
- [ ] Replayed, expired, or wrong-sender `Cancel` taps are safely rejected with zero side effects.
- [ ] Post-connect confirmation and **Chat Help** / **Blocked Write** / **Unsupported Read** replies include `Cart`, `Addresses`, and `Orders` buttons routed without calling Groq.
- [ ] Targeted tests and Ruff pass.
