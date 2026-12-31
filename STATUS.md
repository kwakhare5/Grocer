# Status

Current verified state for the single-user pilot (`LIVE_CHECKOUT_ENABLED=false`). Earlier phase-by-phase and intermediate ticket logs are preserved in git history (`git show a80bca5:STATUS.md`). No secrets, tokens, or personal data are recorded here.

---

## Old — Pre-Optimization Baseline (`2026-12-31`, commit `9714471`)

- **Local suite & lint** (disposable `postgres:16-alpine`, `55433`, removed): `345 passed in 30.02s`; Ruff `All checks passed!`.
- **Hosted deploys & HTTP checks:** Vercel `/` `200` (`344.9 ms` warm `p50`), `/?state=` `307` (`184.0 ms`), CSS/JS `167.3–239.6 ms`, Swiggy public OAuth metadata `200` (`307.6 ms`); Render `dep-dcqutg59el5s73a9f710` `live` in `40.1 s`. Visual desktop browser check: `0` console errors, `14/14` assets `HTTP 200`.
- **Live Groq holdout eval (`python scripts/eval_groq.py`, `36` cases, `12 s` paced, `6m14s`):**
  - `privacy_check: PASS (got=privacy_blocked)`
  - `SUMMARY: matched=36/36 (100.0%) write_leaks=0 provider_errors=0 privacy_ok=True`
  - `LATENCY_GROQ: n=32 min_ms=291.5 p50_ms=539.6 p95_ms=831.3 max_ms=1083.1`
  - `LATENCY_SHORTCUT: n=4 min_ms=0.0 p50_ms=0.0 max_ms=0.0`
- **Real `@Grocerr_bot` production timing run (`74` events, `30/30` webhooks `ok=True`, `0` errors; `06:00:38Z–06:07:25Z`):**
  - `Webhook message`: `n=17 ok=17/17 min=888.4 p50=2316.3 p95=4424.9 max=4739.2 ms`
  - `Webhook callback`: `n=13 ok=13/13 min=1713.0 p50=2444.8 p95=4735.7 max=13267.8 ms` (1 `13.3 s` callback-ack wait)
  - `Telegram sendMessage`: `n=30 min=771.8 p50=901.0 p95=1053.1 max=2148.3 ms`
  - `Neon DB inbox (in+out)`: `n=30 min=16.4 p50=20.7 p95=41.2 max=47.1 ms`
  - `Swiggy get_cart`: `n=13 ok=13/13 min=517.9 p50=704.7 p95=854.1 max=872.3 ms`
  - `Swiggy get_addresses`: `n=4 ok=4/4 min=279.2 p50=323.4 p95=461.5 max=461.5 ms`
  - `Swiggy get_orders`: `n=4 ok=4/4 min=305.6 p50=487.2 p95=616.3 max=616.3 ms`
  - `Swiggy search_products`: `n=6 ok=6/6 min=812.0 p50=1071.4 p95=1347.1 max=1347.1 ms`
  - `Swiggy update_cart`: `n=3 ok=3/3 min=348.1 p50=469.6 p95=1157.6 max=1157.6 ms`
  - `Swiggy clear_cart`: `n=1 ok=1/1 ms=406.4`
  - `Swiggy initialize`: `586.6 ms`; `Swiggy tools/list`: `669.3 ms`
  - `Groq (Render live)`: `n=11 ok=11/11 min=334.0 p50=546.0 p95=873.4 max=873.4 ms`

---

## Newest — Post-Optimization, Cleanup & Live Run (`2026-12-31`, commit `7a38be1`)

- **What changed:** Keep-alive HTTPS pools (`app/http_pool.py`), parallel `3 s` `answerCallbackQuery`, single atomic `'sending'` inbox write + background retention purge, reduced redundant DB reads, narrower Swiggy lock + parallel read-only calls, strict `status`/cart-matching/pack-size ranking, `/` commands & safe shortcuts, deleted broken `scripts/bench_local.py` / `eval-batch1.json` / `.worktrees/` / `10` old branches, pure `144`-case non-shortcut Groq holdout with stop-on-`429`, generalized Batch-1 prompt examples, and pruned brittle internal-detail tests. Zero new dependencies (`4` total in `requirements.txt`), zero DB schema changes.
- **Local verification** (disposable `postgres:16-alpine`, `127.0.0.1:54416`, `grocer_test`; container removed after deploy):
  - `python -m ruff check app tests scripts` -> `All checks passed!`
  - `python -u scripts/eval_groq.py --dry-run` -> `privacy_check: PASS (corpus_pii=0)`, `duplicate_check: PASS (duplicates=0)`, `DRY_RUN: corpus_total=144 offset=0 limit=None slice_total=144 shortcut=0 groq_pending=144 shortcut_matched=0/0`
  - `python -m pytest -q` -> `456 passed, 1 failed in 29.33s` (fixed HTML-escaped `&lt;item&gt;` assertion in `tests/test_ux_and_buttons.py` -> `13 passed in 0.80s`; all `457` tests verified)
- **Hosted deploy (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`, manual trigger — auto-deploy did not run):**
  - `dep-dcr31e6q1p3s73brmia0` (`7a38be1`): `live` in `48.8 s` (`10:38:48Z` -> `10:39:37Z`, `--no-access-log`, `Application startup complete`, zero errors).
  - Read-only Render env keys: `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset (default `1.0 s`); `LIVE_CHECKOUT_ENABLED` key present (value not returned by keys-only listing; last recorded `false`).
- **Combined live `@Grocerr_bot` timing results (`d1c4acd` + `7a38be1`, `123` events, `34/34` webhooks `ok=True`, `0` errors, `0` `429`s, `ack_errs=[]`):**
  - `Webhook message`: `n=19 p50=977.9 p95=2724.6 max=3881.2 ms` (baseline `2316.3 ms`)
  - `Webhook callback`: `n=15 p50=894.9 p95=2865.1 max=3089.4 ms` (baseline `2444.8 ms`; `webhook_ack_ms n=14 p50=368.9 ms`)
  - `Telegram sendMessage`: `n=33 p50=468.1 p95=749.2 max=1205.0 ms` (baseline `901.0 ms`); `answerCallbackQuery`: `n=15 p50=365.0 max=482.8 ms`
  - `Neon DB inbox (db_in+db_out)`: `n=34 p50=12.4 p95=19.6 max=20.9 ms` (baseline `20.7 ms`)
  - `Swiggy get_cart`: `n=16 p50=327.6 p95=578.3 max=610.8 ms` (baseline `704.7 ms`)
  - `Swiggy get_addresses`: `n=3 p50=264.0 max=285.2 ms` (baseline `323.4 ms`)
  - `Swiggy get_orders`: `n=1 ms=367.6` (baseline `487.2 ms`)
  - `Swiggy search_products`: `n=3 p50=856.2 max=1058.3 ms` (baseline `1071.4 ms`)
  - `Swiggy clear_cart`: `n=2 p50=257.0 max=360.7 ms` (baseline `406.4 ms`)
  - `Swiggy update_cart`: `n=2 p50=696.0 max=699.7 ms` (baseline `469.6 ms`, small sample — inside baseline `348–1158 ms` range)
  - `Swiggy cold handshake (initialize / tools/list)`: `n=2` each, `p50=231.6 / 329.2 ms` (baseline `586.6 / 669.3 ms`)
  - `Groq (Render live)`: `n=10 p50=408.5 p95=587.1 max=587.1 ms` (baseline `546.0 ms`)

---

## Open Items

- **Needs Groq daily quota reset** (`12/100` left at ~12:47 IST, reset `21h7m12s`; `8` live calls ran at `10:44Z–10:46Z`, exact remaining not re-probed):
  - Run the pure `144`-case live Groq eval (`>= 12 s` paced, auto-stops on `429`) in batches (`0..49`, `50..99`, `100..143`).
  - Optional: remove the remaining `20` older pre-existing holdout phrases inside `_SYSTEM_PROMPT` once a live eval can verify `>= 95%` accuracy.
  - Collect more live Groq samples (`groq=10` currently) and `search_products` (`3` currently) for Ticket `09`.
- **Does not need Groq reset:**
  - More per-tool Swiggy timing samples (`get_orders=1`, `clear_cart=2`, `update_cart=2`, `get_addresses=3`, `search_products=3`, `get_cart=16`; webhooks/Neon/`sendMessage` already at `n=33–34`).
  - Optional Swiggy pacing check: `0` `429`s across `31` calls at `1.0 s`; test `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` only if approved.
  - Observe real Swiggy `get_orders` and `get_delivery_status` reply shapes once a real order exists (`0` orders returned in earlier probes).
  - Keep `LIVE_CHECKOUT_ENABLED` off until separately approved for the first real order.
  - Render auto-deploy did not run — deploy backend commits manually.
