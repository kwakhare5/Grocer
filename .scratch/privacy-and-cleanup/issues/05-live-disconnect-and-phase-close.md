# 05: Integration check, live disconnect proof, and Phase 6 close

**What to build:** Verify all Phase 6 slices together locally, then (with separate operator approval) deploy the updates and confirm live `/disconnect` removes the encrypted connection row in Neon, updating `STATUS.md` and the Phase 6 checklist with redacted proof and the pre-Phase-7 key-rotation reminder.

**Blocked by:** 01: Data inventory and accurate privacy copy, 02: Automatic 24-hour Telegram inbox cleanup, 03: Complete in-memory wipe on disconnect and reconnect, 04: Active 10-minute timer eviction for sign-in attempts.

**Status:** in-progress (local checks done; live deploy/disconnect awaiting separate approval)

- [x] Full local test suite and Ruff check pass against disposable local PostgreSQL with zero warnings/errors introduced and `LIVE_CHECKOUT_ENABLED=false`.
- [x] `STATUS.md` links the data inventory, records dated synthetic results separately from live proof, documents the honest idle-cleanup limit for numeric Telegram update IDs, and explicitly notes the pre-Phase-7 key-rotation gate (no secret values printed).
- [ ] With separate approval before any push/deploy or live Telegram action: live `/disconnect` is confirmed in `@Grocerr_bot` with redacted Neon `grocer_confirmed_connections` row count `0` (and optional reconnect confirmed if desired).
- [x] Only proven items in `phases/06-privacy-and-more-users.md` are checked off; any unapproved live step stays clearly marked pending.
