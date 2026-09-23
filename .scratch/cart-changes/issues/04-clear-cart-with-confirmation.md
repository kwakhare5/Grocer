# 04: Clear cart with confirmation button

**What to build:** Enable **Cart Clear** behind a mandatory fresh inline Telegram confirmation button tap so no text message can accidentally empty the cart. Update **Chat Help**, **Unsupported Read**, and **Blocked Write** replies to reflect Phase 4's supported cart changes while keeping multi-item edits, orders, tracking, support, and checkout honest and locked off.

**Blocked by:** 02: Safe add one item end-to-end.

**Status:** done (local synthetic proof; live write slice gated in Ticket 05)

- [x] **Interpretation** validates `cart_clear` with `query`, `quantity`, and `prompt` all `null` and rejects extra fields.
- [x] Text `"clear cart"` or `"yes"` never calls `clear_cart`. First reads fresh `get_cart`; if empty, replies `"Your Swiggy cart is empty."` with no button or write.
- [x] Non-empty cart sends an inline confirmation button (`cc_` prefix, 10-minute expiry, one-use, snapshot-bound, allowed sender only). Rejects wrong sender, expired, replayed, and stale-snapshot taps with zero writes.
- [x] Valid confirmation tap calls `clear_cart`, re-reads fresh `get_cart` to verify emptiness, and sends a grounded reply as a normal message; failed/timed-out write or post-write read returns an **Uncertain Write** reply with zero blind retry.
- [x] **Chat Help**, **Unsupported Read**, and **Blocked Write** replies accurately describe what works now vs. what stays disabled (`LIVE_CHECKOUT_ENABLED=false`).
- [x] Synthetic tests (disposable local PostgreSQL + boundary fakes) and targeted Ruff pass.
