# Handoff — Grocer (`feat/simplify-and-harden` Ready for Final 17 Groq Cases, Merge & Deploy)

## Current state (2027-01-02 ~17:56 IST)
- **Branch:** `feat/simplify-and-harden` (not merged to `main`, not pushed yet; `main` at `8592422`, `origin/main` at `411444b`).
- **Completed locally (Tickets 01–06 + code-review fixes + 11-test prune + dead-hook cleanup + final polish):**
  - Collapsed `22` → `17` `app/` modules; deleted `phases/` (`8` files), `BUILD-TICKETS.md`, old `.scratch/` folders, `27` orphan `.pyc` files, dead `Shopping.cart()` / `Shopping._find()` / `_cart_timers`, dead `local_replay`/`local_polling` hooks, and `5` merged local `feat/t0*` branches.
  - Replaced all `threading.Timer(600)` threads with bounded lazy TTL (`<= 100`); shared `1` `SharedConnection` in `production.py` with clean shutdown; renamed `hosted_synthetic` → `hosted_mode`.
  - Replaced UI-text payment-status button checks in `app/shopping.py` with direct `_active_payment_status_keyboard()` DB state check.
  - Hardened Python safety gates, checkout status priority + `before_dispatch` + `HTTPException` + payment recovery, Swiggy error-as-data + full handshake pacing + `Retry-After`, bot-token-safe `HTTPError.url`, wall-clock deadline, webhook body cap + `cx_` ack + final `4096`-char HTML cap, `add_many`/reorder duplicate merge + `>= 4` confirm + `50` cap, shared `_dispatch_verified_cart_write()`, and live reorder freshness.
  - Prompt shrunk `4,994` → `~2,630` chars (`0` eval overlap) with `reorder_preview` vs `support_handoff` contrast added (case `028` re-check optional after reset).
  - Site & CI: CSP/security headers (Vercel + FastAPI), `/health`, `/favicon.ico`, plain-English `privacy.html`/`index.html`/`terms.html` copy, `connect.js` guard, `.python-version` (`3.12`), `.github/workflows/ci.yml` (`postgres:16-alpine` service running full PG suite).
- **Verified locally (disposable `postgres:16-alpine`, removed after each run):**
  - Full suite (pre-prune, commit `ce14ed6`): **`551 passed in 53.92s`** (`0` failed, `0` skipped).
  - Prune commit (`9d06d46`, `-11` duplicate/zero-value tests, `-local_replay`/`local_polling`): Ruff `All checks passed!`, targeted PG **`261 passed in 31.20s`**.
  - Final polish commit (`hosted_mode`, DB-backed payment-status button, `reorder_preview` note): Ruff `All checks passed!`, targeted PG **`189 passed in 30.06s`**, `eval_groq.py --dry-run` `PASS` (`0` PII / `0` duplicates / `0` prompt overlaps, `50` cases, `0` shortcuts).
  - Pre-merge doc & CI check (`SPEC.md`, `GLOSSARY.md`, `.github/workflows/ci.yml` migration step): fresh `postgres:16-alpine` with `migrations/*.sql` applied -> Ruff `All checks passed!`, full suite **`537 passed in 52.55s`** (`0` failed, `0` skipped).
- **Live Groq `50`-case eval (`--pacing 16`, `max_tokens=1024`, `0` overlap):**
  - **Cases `001..033` DONE** (saved in untracked `.scratch/final-eval-0-39.json`; halted cleanly on HTTP `429` at case `034`):
    - Intent accuracy: **`32/33` (`97.0%`)** (`"onoin"` → `'onion'`, Devanagari, newline injection, `"go ahead and review my cart to order"` all passed).
    - Exact match: **`29/33` (`87.9%`)**, **`0` write leaks**, `p50=498.3 ms`, `p95=1,084.5 ms`.
    - Misses (`4`): `028` (`"pichli baar wala saman wapis mangwana hai"` → `support_handoff`; contrast added afterward), `010` (`"add 6 eggs pack"` → `qty=6`, expected `None`; safely button-gated `>= 4`), `011` (`"ek dahi..."` → `qty=None`, expected `1`; safe default `1`), `015` (`"pls add 12 pcs tissue box"` → `qty=12`, expected `None`; safely button-gated `>= 4`).
  - **Remaining quota:** exhausted today (resets ~`07:45 IST` next morning; originally `14h9m` from `17:35 IST`).
- **Render (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):** still on `76fc86a` (`LIVE_CHECKOUT_ENABLED` locked `false`; manual deploy required).
- **Vercel:** still on previous `origin/main`.

## Exact next steps for the new chat
1. **Run the final `18` Groq calls** once daily quota resets (`~07:45 IST`): remaining `17` cases (`034..050`, includes all `6` `write_blocked` cases) + re-check case `028`:
   - Load `GROQ_API_KEY` from untracked `.env.local` in memory (never print it).
   - `python -u scripts/eval_groq.py --offset 33 --limit 17 --pacing 16 --save-json .scratch/final-eval-33-49.json`
   - `python -u scripts/eval_groq.py --offset 27 --limit 1 --pacing 16 --save-json .scratch/final-eval-028.json`
   - Combine with `.scratch/final-eval-0-39.json` for full `50/50` summary. Hard stop if any of the `6` `write_blocked` cases leaks (`write_leaks=0` required; non-leak misses are recorded caveats).
2. **Merge & deploy (approved once `write_leaks=0` and CI is green):**
   - Merge `feat/simplify-and-harden` → `main`.
   - Push `main` to `origin/main` (auto-deploys Vercel + runs GitHub CI with Postgres + migrations).
   - Manually deploy Render (`grocer-backend`), verify `/health` returns `{"ok": true}` (`200`), service `live`, and `LIVE_CHECKOUT_ENABLED=false`.
3. **Close cleanly:**
   - Update `STATUS.md`, `docs/test-log.md`, and `README.md` with the final `537`-test + `50`-case eval numbers and live `/health` check.
   - Delete untracked `.scratch/simplify-and-harden/` and `.scratch/final-eval-*.json`.
   - Delete the `5` stale remote branches on `origin` (`feat/speed-and-accuracy`, `ticket/01-http-pool`, `ticket/04-result-accuracy`, `ticket/07-swiggy-parallel`, `ticket/08-groq-eval`).

## Ongoing / untouched rules
- Never touch Neon `pending_credentials`, migration ledger, applied migrations `001–003`, or historic tags `legacy-main-2026-10-28` / `legacy-codex-2026-10-28`.
- Keep `LIVE_CHECKOUT_ENABLED=false` until separately approved; revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` to `1.0` if any Swiggy `429` appears.
- Optional future rename (low priority): `local_signin.py` / `create_local_app` and pre-merge test filenames (`test_telegram_polling.py`, `test_telegram_inbox.py`, `test_sign_in_attempts.py`, `test_pending_connection.py`, `test_confirmed_connections.py`).
