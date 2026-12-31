# Handoff — Grocer (Speed Rollout Live + Safe Cleanup Done)

## Current state (2026-12-31)
- **Git:** `main` and `origin/main` synced (code live at `fb4bc67`; latest commits are doc/handoff updates only). `feat/speed-and-accuracy` is already merged (`d1c4acd`); stale `phase1-hosted-integration` branch left untouched.
- **Hosted backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, free plan, `--no-access-log`, `LIVE_CHECKOUT_ENABLED=false`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, Swiggy pacing default `1.0 s`).
  - **Live on `fb4bc67`** (`dep-dcqvvhdckfvc73apqvhg`, manual trigger — auto-deploy did not run).
- **Hosted website (Vercel):** `https://grocerr.vercel.app/` (`HTTP 200`, `/?state=` → `307` Render `/oauth/callback`).
- **Verification baseline (`2026-12-31`, `fb4bc67`):**
  - Local (`postgres:16-alpine` container `grocer-speed-test-20261231` on `127.0.0.1:61884`, still running): `449 passed in 37.46s`, Ruff `All checks passed!`.
  - Safe cleanup shipped (`fb4bc67`, net `−344` lines): removed dead `NoRedirect`/`ReplyPlanner`, unused `TelegramInbox.claim`/`begin_send`/`_maybe_purge`, old-copy `test_website.py` checks, print-only timing test, duplicate test clusters, and `TrackingLock` mock check.
  - Live Groq prompt-fix check (`2/2`, `12 s` paced): `'onoin'` → `search` (`query='onion'`, `611.1 ms`); `'add 6 eggs pack'` → `cart_add` (`query='eggs'`, `qty=None`, `643.4 ms`).
  - Live Groq Batch 1 (`0..59`, `.scratch/speed-and-accuracy/eval-batch1.json`): `48/60` (`SHORTCUT: 6/6`, cases `001–045` real Groq `42/43` = `97.7%`, `p50 ≈ 483 ms`; local network drop caused `046–060` `provider_error`s).
  - Live Render before → after (`9714471` → `d1c4acd`, `14/14` webhooks `ok`, `0` errors, small sample):
    - Button tap E2E `p50`: `2,444.8 ms` → **`864.3 ms`** (`n=8`, `max=2,865 ms`)
    - Message E2E `p50`: `2,316.3 ms` → **`901.3 ms`** (`n=6`, `max=3,881 ms`)
    - Telegram `sendMessage` `p50`: `901.0 ms` → **`381.9 ms`** (`n=13`, `max=832 ms`); parallel `answerCallbackQuery`: **`347.5 ms`** (`n=8`, `errs=[]`)
    - Neon DB inbox (`db_in` + `db_out`): `20.7 ms` → **`~12.2 ms`** (`n=14`)
    - Swiggy `get_cart`: `704.7 ms` → **`375.3 ms`** (`n=8`); `get_addresses`: `323.4 ms` → **`196.1 ms`** (`n=2`); handshake: `586.6 / 669.3 ms` → **`226.0 / 370.9 ms`** (`n=1` each); `search_products`: `1,071.4 → 1,058.3 ms` (`n=1`); `update_cart`: `469.6 → 699.7 ms` (`n=1`); `clear_cart`: `406.4 → 360.7 ms` (`n=1`)
    - Groq live on Render: `546.0 ms` (`n=11`) → **`381.9 ms`** (`n=2`)

## Next steps for the new chat
1. **Finish live Groq eval (`scripts/eval_groq.py`, `144` cases, strict `FIELD_FAIL` checks):**
   - Wait for a fresh daily free-tier quota window (`~100/day` seen previously; today's quota is nearly spent).
   - Re-run `045..59` (`python -u scripts/eval_groq.py --offset 45 --limit 15 --pacing 12 --save-json .scratch/speed-and-accuracy/eval-batch1-retry.json`).
   - Run remaining `60..143` in 1–2 batches (`--offset 60 --limit 50` and `--offset 110 --limit 34`, `12 s` paced) and stop immediately on any `429`.
2. **Collect `n=30+` real `@Grocerr_bot` timing samples (Ticket `09`):** pull Render `event=timing` logs after real usage across all Swiggy tools (`get_cart`, `get_addresses`, `get_orders`, `search_products`, `update_cart`, `clear_cart`), `ack_ms`, Telegram `sendMessage`, Groq, and Neon DB; update `STATUS.md`, `docs/test-log.md`, and `README.md`.
3. **Optional Swiggy pacing check (Ticket `07`):** test `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` on Render only after confirming zero `429`s; revert immediately to `1.0` if any `429` appears.
4. **Optional test cleanup:** rewrite remaining private-helper tests identified in the `prune-tests` audit (`test_ux_and_buttons.py`, `test_shopping.py:8-12`, `test_sign_in_attempts.py:71-121`, `test_session_db_reads.py:91-141`, `_SESSION_CACHE` checks in `test_addresses.py`).
5. **Cleanup when done testing:** `docker rm -f grocer-speed-test-20261231`.
6. **Earlier open items unchanged:** observe real Swiggy past-order/tracking shapes once a real order exists; keep `LIVE_CHECKOUT_ENABLED=false`.

## Guardrails
- Disposable local PostgreSQL only — never test against Neon.
- Never print or commit `GROQ_API_KEY`, tokens, user IDs, addresses, or items.
- Render auto-deploy did not run — deploy manually after pushing backend commits.
