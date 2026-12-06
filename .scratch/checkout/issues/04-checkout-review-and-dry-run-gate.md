# 04: Checkout Review and dry-run Checkout Gate

**What to build:** End-to-end **Checkout Review** triggered by everyday checkout phrases (`"checkout"`, `"place my order"`, `"order my cart"`), showing items, fees, verified total, delivery address, safe payment option, and a one-use 10-minute `co_` confirmation button. Tapping the button executes Locks 1 and 2 (sender, expiry, **Cart Fingerprint**, immediate re-read drift check, **Budget Cap**, no active **Uncertain Order**) and stops safely at Lock 3 while `LIVE_CHECKOUT_ENABLED=false` with `"Live checkout is disabled. No order was placed."`.

**Blocked by:** 01, 02, 03.

**Status:** ready-for-agent

- [ ] Conversation boundary recognizes `checkout_request` cleanly while keeping mixed requests (`"add milk and checkout"`), bare `"yes"`, payment secrets, and `"buy it anyway"` overrides refused or clarified.
- [ ] Empty cart, out-of-stock item, incomplete/mismatched bill, over-budget cart (`> ₹1,000.00`), or active **Uncertain Order** returns an honest blocking reply with no confirmation button.
- [ ] Valid cart shows a grounded **Checkout Review** formatted cleanly for Telegram with a single one-use 10-minute `co_` confirmation button (text `"yes"` never triggers dispatch).
- [ ] Wrong sender, non-private chat, expired token, replayed token, or stale connection snapshot is rejected with zero money calls.
- [ ] Tapping `co_` immediately re-reads live `get_cart` and `get_addresses`, verifies the **Cart Fingerprint** still matches, and rejects any item/price/quantity/address drift with a fresh-review prompt.
- [ ] With `LIVE_CHECKOUT_ENABLED=false`, a valid tap confirms Locks 1–2 passed and returns `"Live checkout is disabled. No order was placed."` with zero calls to `checkout`/`confirm_order`.
- [ ] End-to-end webhook + disposable PostgreSQL + fake Swiggy/Groq tests and Ruff pass locally.
