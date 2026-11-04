# 01: Data inventory and accurate privacy copy

**What to build:** Document every persisted table and in-memory store in a single concise data inventory, align the Privacy Policy and landing page copy with what Grocer actually stores, and update the roadmap title to single-user privacy and data cleanup.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] A concise data inventory document lists every database table (`grocer_confirmed_connections`, `grocer_telegram_inbox`, and untouched legacy `pending_credentials`) and every in-memory store (**Pending Connection**, sign-in attempts, disconnect requests, **Active Address**, shopping/cart choice caches, Swiggy MCP session hash cache) with exact fields, PII status, purpose, retention, and deletion trigger.
- [x] The data inventory notes the honest idle-cleanup limit for numeric Telegram update IDs and lists the pre-Phase-7 key-rotation gate for the four previously shared secrets without printing any secret values.
- [x] The Privacy Policy page accurately states: encrypted Swiggy connection until disconnect, numeric Telegram update IDs purged after 24 hours, and addresses/orders kept in memory only (up to 10 minutes or restart) and never sent to AI.
- [x] The landing page text matches the Privacy Policy without misleading claims about persisted 24-hour address/order snapshots, and preserves existing layout and styling rules (no inline styles).
- [x] The Phase 6 entry in the build roadmap says privacy and data cleanup (single-user only, no "more users").
- [x] Relevant website tests and Ruff pass.
