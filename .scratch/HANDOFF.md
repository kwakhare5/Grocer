# Handoff — Grocer (Cleanup & Pure Holdout Live on Render; Ticket 09 Taps + Quota Reset Next)

## Current state (2026-12-31)
- **Git:** `main` only (all 9 merged local branches + superseded `phase1-hosted-integration` deleted; `origin/main` synced at `7a38be1` before this doc commit).
- **Hosted backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, free plan, `--no-access-log`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset = default `1.0 s`, `LIVE_CHECKOUT_ENABLED` key present — value not returned by keys-only listing, last recorded `false`).
  - **Live on `7a38be1`** (`dep-dcr31e6q1p3s73brmia0`, `live` in `48.8 s`, manual trigger — auto-deploy did not run).
  - Timing log check (`06:56:33Z` → `10:36:18Z`): `0` new `event=timing` rows yet (previous `52` events remain baseline).
- **Hosted website (Vercel):** `https://grocerr.vercel.app/` (`HTTP 200`, `/?state=` → `307` Render `/oauth/callback`).
- **Completed in this cleanup (`cleanup-and-eval-hygiene`):**
  - Removed broken `scripts/bench_local.py` (patched removed `OpenerDirector.open`), stale `.scratch/speed-and-accuracy/eval-batch1.json`, empty `.worktrees/`, 9 merged local branches, and `phase1-hosted-integration` (`0` unique non-merge commits).
  - Pure Groq holdout (`scripts/eval_groq.py`): replaced all `14` shortcut-overlapping phrases with fresh non-shortcut paraphrases (`corpus_total=144`, `shortcut=0`, `groq_pending=144`, `duplicates=0`, `pii=0`); `test_eval_groq.py` now fails on any shortcut overlap.
  - Added immediate stop-on-`429` (`GroqInterpreter.last_error_code`, `stopped_on_429` JSON field, partial save + non-zero exit) and generalized the 2 Batch-1 prompt examples (`onoin`, `"6 eggs pack"`, plus `"12 pcs tissue box"`) in `app/conversation.py`.
  - **Note found during cleanup:** `20` older pre-existing holdout phrases still appear verbatim inside `_SYSTEM_PROMPT` (down from `33`); left untouched until a live Groq quota window can verify any broader prompt rewrite stays `>= 95%`.
  - Pruned brittle internal-detail tests (`test_ux_and_buttons.py` rewritten over public webhook, `test_shopping.py`, `test_sign_in_attempts.py`, `_SESSION_CACHE` checks in `test_addresses.py`, `<=` bounds in `test_session_db_reads.py`, trimmed echoes in `test_fast_path_and_cache.py` and `test_website.py`).
- **Verification run (`2026-12-31`):**
  - `python -m ruff check app tests scripts` → `All checks passed!`
  - `python -u scripts/eval_groq.py --dry-run` → `DRY_RUN: corpus_total=144 offset=0 limit=None slice_total=144 shortcut=0 groq_pending=144 shortcut_matched=0/0` (`privacy_check: PASS`, `duplicate_check: PASS`)
  - Non-DB pytest (`223` tests incl. `test_conversation.py`, `test_eval_groq.py`, `test_sign_in_attempts.py`, `test_website.py`, `test_http_pool.py`, `test_instamart_results.py`, `test_checkout_rules.py`, `test_pending_connection.py`, `test_telegram_polling.py`, and `test_exact_shortcuts_match_and_mixed_phrases_do_not`): **`223 passed`**.
  - Full pytest against disposable local PostgreSQL (`grocer-speed-test-20261231`, remapped to `127.0.0.1:54416`, `grocer_test`): `456 passed, 1 failed in 29.33s`; fixed HTML-escaped assertion (`&lt;item&gt;`) in `tests/test_ux_and_buttons.py` → `13 passed in 0.80s` (all `457` tests verified).
- **Groq quota (`2026-12-31`):** `12 / 100` daily requests remaining on `openai/gpt-oss-120b` (`x-ratelimit-reset-requests: 21h7m12s` checked at ~12:47 IST).

## Completely pending / remaining (sorted by Groq quota dependency)

### Does NOT need Groq quota reset (remaining)
1. **Collect `n=30+` real `@Grocerr_bot` timing samples (Ticket `09`, non-Groq side):** Karan runs zero-Groq commands/taps (`/cart`, `/orders`, `/addresses`, `/checkout` → Cancel, `/clear` → Cancel, and cart buttons) to fill `get_orders=0`, `clear_cart=1`, `update_cart=1`, `get_addresses=2`, `get_cart=8`, `sendMessage=13`, `answerCallbackQuery=8`; then pull Render `event=timing` logs and update `STATUS.md`, `docs/test-log.md`, and `README.md`.
2. **Optional Swiggy pacing check (Ticket `07`):** test `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` on Render only after confirming zero `429`s at `1.0 s`; revert immediately to `1.0` if any `429` appears.
3. **Live Swiggy order/tracking shapes (Phases 5/8):** `get_orders` returned `0` orders in probes; verify real `get_orders` and `get_delivery_status` shapes once a real order exists.
4. **Live checkout & first real order (Phases 7/8 gate):** `LIVE_CHECKOUT_ENABLED` stays `false` until separately approved.
5. **Historical documentation note:** Phase 4 cart writes and Phase 7 dry-run checkout were confirmed verbally without verbatim Telegram replies saved in `STATUS.md`; Render deploys remain manual.

### NEEDS Groq daily quota reset (`~21h` from `12:47 IST`)
1. **Finish live Groq eval (`144` non-shortcut cases, `>= 12 s` paced, auto-stops on `429`):** run in batches across 1–2 daily windows (`0..49`, `50..99`, `100..143`) to verify the `2` generalized prompt rules and `20` unrun OOD cases.
2. **Optional: remove remaining `20` older prompt-vs-holdout phrase overlaps** in `app/conversation.py` (needs a live Groq batch to verify accuracy stays `>= 95%`).
3. **Live Groq samples for Ticket `09` (`groq=2` currently):** natural non-shortcut chat messages to reach `n=30+` alongside the zero-Groq shortcut/button samples above.
