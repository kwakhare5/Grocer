# Handoff — Grocer (`feat/simplify-and-harden` Ready for PG Suite, Live 50-Case Eval, and Deploy)

## Current state (2027-01-02 ~17:30 IST)
- **Branch:** `feat/simplify-and-harden` (not pushed, not merged to `main` yet; `main` at `8592422`, `origin/main` at `411444b`).
- **Completed locally (Tickets 01–06 + all code-review fixes):**
  - Collapsed `22` → `17` `app/` modules (merged `confirmed_connections` + `pending_connection` → `connections.py`; `sign_in_attempts` → `local_signin.py`; `disconnect_requests` + `telegram_inbox` + `telegram_polling` → `telegram_webhook.py`).
  - Deleted `phases/` (`8` files), `BUILD-TICKETS.md`, old `.scratch/` folders, `27` orphan `.pyc` files, dead `Shopping.cart()` / `Shopping._find()` / `_cart_timers`, and `5` merged local `feat/t0*` branches.
  - Eliminated all `threading.Timer(600)` threads (bounded lazy TTL dicts `<= 100` everywhere); shared `1` `SharedConnection` in `production.py` with clean shutdown in `lifespan`.
  - Hardened Python safety guards: Unicode/bidi/control-char stripping, newline flattening, obfuscated phone/email/OTP/card/Aadhaar/UPI blocking pre- and post-Groq, `max_tokens=1024`, thread-safe `rate_limited`, compact leak-free `_SYSTEM_PROMPT` (`4,994` → `2,566` chars, `0` eval overlap).
  - Hardened checkout & cart: inner `orderStatus`/`paymentStatus` priority, `before_dispatch` check, `http.client.HTTPException` handling, DB-error guards, wired read-only `"Check payment status"`, `toPay > 0` + `bill_lines` fingerprint, merged duplicate `spin_id`s before `>= 4` confirm & `50` cap, shared `_dispatch_verified_cart_write()` verification across all cart writes + reorder live freshness check.
  - Hardened Swiggy/HTTP/webhook/site: error-as-data fixes, full handshake pacing + `Retry-After`, bot-token-safe `HTTPError.url`, wall-clock deadline (including `getresponse()`), webhook body cap + `cx_` ack + final `4096`-char HTML cap, security headers on Vercel & FastAPI, `/health`, `/favicon.ico`, honest `privacy.html`/`index.html`/`terms.html` copy, `.python-version`, `.github/workflows/ci.yml` (with `postgres:16-alpine` service).
- **Verified locally (`feat/simplify-and-harden`):**
  - `python -m ruff check app tests scripts` → `All checks passed!`
  - `python -m pytest -q` → `367 passed, 184 skipped in 14.53s` *(Docker daemon was stopped, so `184` PG-backed tests skipped)*
  - `python -u scripts/eval_groq.py --dry-run` → `privacy_check: PASS`, `duplicate_check: PASS`, `overlap_check: PASS`, `corpus_total=50 shortcut=0 groq_pending=50`
- **Render (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):** still on `76fc86a` (`LIVE_CHECKOUT_ENABLED` locked `false`; manual deploy required after merge to `main`).
- **Vercel:** still on previous `origin/main` (`HTTP 200`, `/?state=` → `307`).
- **Groq quota:** ~`39/100` daily requests remaining today (reset ~`20:51 IST`; limit `100` req/day & `8,000 TPM`).

## Remaining steps to close
1. **Run DB-backed tests** once Docker is running (`GROCER_TEST_DATABASE_URL` pointing to a disposable local `postgres:16-alpine` container): verify all `551` tests (`367 + 184`) pass.
2. **Run live `50`-case Groq eval** after quota reset (~`20:51 IST`):
   - `python -u scripts/eval_groq.py --pacing 16 --save-json .scratch/final-eval-50.json`
   - Goal: `0` write leaks, `>= 96%` accuracy (note `max_tokens=1024` default now applies automatically).
3. **Merge & deploy (with approval):** merge `feat/simplify-and-harden` → `main`, push to `origin/main` (auto-deploys Vercel + triggers new GitHub CI with Postgres), manually deploy Render, confirm `/health` + `live` + `LIVE_CHECKOUT_ENABLED=false`.
4. **Update final docs & tidy:** record final `50`-case eval & PG test numbers in `STATUS.md`, `docs/test-log.md`, and `README.md`; remove `.scratch/simplify-and-harden/` once merged; optionally delete the `5` stale remote branches on `origin`.
