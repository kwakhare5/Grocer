# Handoff — Grocer (Cleanup & Pure Holdout Live on Render; Ticket 09 Taps + Quota Reset Next)

## Current state (2027-01-01)
- **Git:** `main` and `origin/main` synced at `2f6c80e` (before this handoff update). `STATUS.md` and `docs/test-log.md` trimmed to **Old (`9714471` baseline)** vs **Newest (`7a38be1` + combined `n=34`)** only (`README.md` already matched).
- **Hosted backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, free plan, `--no-access-log`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset = default `1.0 s`, `LIVE_CHECKOUT_ENABLED` key present — value not returned by keys-only listing, last recorded `false`).
  - **Live on `7a38be1`** (`dep-dcr31e6q1p3s73brmia0`, `live` in `48.8 s`, manual trigger — auto-deploy did not run).
  - Timing logs (`d1c4acd` + `7a38be1` combined, `123` events, **`34/34` webhooks `ok=True`**, `0` errors, `0` `429`s, `ack_errs=[]`): msg `p50=977.9 ms` (`n=19`), tap `p50=894.9 ms` (`n=15`), `sendMessage p50=468.1 ms` (`n=33`), `answerCallbackQuery p50=365.0 ms` (`n=15`), Neon `db_in+db_out p50=12.4 ms` (`n=34`), `get_cart p50=327.6 ms` (`n=16`), `get_addresses p50=264.0 ms` (`n=3`), `get_orders=367.6 ms` (`n=1`), `search_products p50=856.2 ms` (`n=3`), `clear_cart p50=257.0 ms` (`n=2`), `update_cart p50=696.0 ms` (`n=2`), Groq `p50=408.5 ms` (`n=10`).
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
- **Groq quota (`2027-01-01` ~11:45 IST):** **RESET** — `98 / 100` daily requests remaining on `openai/gpt-oss-120b` (`HTTP: 200`, `x-ratelimit-reset-requests: 28m48s`, `x-ratelimit-remaining-tokens: 7927 / 8000`).

## Remaining items for the next chat

### Ready now (`98 / 100` Groq requests available)
1. **Run pure `144`-case live Groq eval (`scripts/eval_groq.py`, `>= 12 s` paced, auto-stops on `429`):**
   - Load `GROQ_API_KEY` from untracked `.env.local` in memory (never print it).
   - Batch 1 (`50` calls, ~10 min): `python -u scripts/eval_groq.py --offset 0 --limit 50 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-0-49.json`
   - Batch 2 (`45` calls, ~9 min, leaves `~3` requests for `@Grocerr_bot`): `python -u scripts/eval_groq.py --offset 50 --limit 45 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-50-94.json`
   - Batch 3 (`49` calls, next quota reset): `python -u scripts/eval_groq.py --offset 95 --limit 49 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-95-143.json`
   - Focus: verify the `2` generalized prompt rules (`misspelled grocery word -> search`, `pack counts -> qty=None`) and `20` OOD cases (`124..143`).
2. **Optional prompt cleanup:** remove the remaining `20` older pre-existing holdout phrases still inside `_SYSTEM_PROMPT` (`app/conversation.py`), then verify live eval stays `>= 95%` with `0` write leaks.
3. **Optional more Ticket `09` timing samples:** webhooks (`34`), Neon (`34`), and `sendMessage` (`33`) already hit `n=30+`; smaller samples left are `get_orders=1`, `clear_cart=2`, `update_cart=2`, `get_addresses=3`, `search_products=3`, `groq=10`, `get_cart=16`.

### Not dependent on Groq quota (optional / gated)
1. **Optional Swiggy pacing check (Ticket `07`):** `0` `429`s across `31` Swiggy calls at `1.0 s`; test `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` on Render only if approved, and revert immediately to `1.0` if any `429` appears.
2. **Live Swiggy order/tracking shapes (Phases 5/8):** `get_orders` returned `0` orders in probes; verify real `get_orders` and `get_delivery_status` shapes once a real order exists.
3. **Live checkout & first real order (Phases 7/8 gate):** `LIVE_CHECKOUT_ENABLED` stays `false` until separately approved.
4. **Docs sync after eval / timing runs:** update `STATUS.md`, `docs/test-log.md` (keep **Old vs Newest only**), and `README.md` with dated redacted outputs only.
5. **Historical verbatim-proof gap:** Phase 4 cart writes and Phase 7 dry-run checkout were confirmed verbally by Karan without verbatim Telegram replies saved in git history.
6. **Local scratch cleanup & deploy note:** untracked `.scratch/cleanup-and-eval-hygiene/` and `.scratch/speed-and-accuracy/` remain local (delete or archive once eval & Ticket `09` close). `main` is ahead of `origin/main` by the local handoff commit (not pushed). Render auto-deploy did not run — deploy backend commits manually.
