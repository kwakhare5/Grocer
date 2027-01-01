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

## Newest — Post-Optimization, Cleanup, `0.5 s` Pacing & Partial Pure Eval (`2027-01-01`, commit `76fc86a`)

- **What changed:** Keep-alive HTTPS pools (`app/http_pool.py`), parallel `3 s` `answerCallbackQuery`, single atomic `'sending'` inbox write + background retention purge, reduced redundant DB reads, narrower Swiggy lock + parallel read-only calls, strict `status`/cart-matching/pack-size ranking, `/` commands & safe shortcuts, deleted broken `scripts/bench_local.py` / `eval-batch1.json` / `.worktrees/` / `10` old branches, pure `144`-case non-shortcut Groq holdout with stop-on-`429`, generalized Batch-1 prompt examples, and pruned brittle internal-detail tests. Zero new dependencies (`4` total in `requirements.txt`), zero DB schema changes.
- **Local verification** (unchanged code since `7a38be1`; disposable `postgres:16-alpine`, `127.0.0.1:54416`, `grocer_test`; container removed after deploy):
  - `python -m ruff check app tests scripts` -> `All checks passed!`
  - `python -u scripts/eval_groq.py --dry-run` -> `privacy_check: PASS (corpus_pii=0)`, `duplicate_check: PASS (duplicates=0)`, `DRY_RUN: corpus_total=144 offset=0 limit=None slice_total=144 shortcut=0 groq_pending=144 shortcut_matched=0/0`
  - `python -m pytest -q` -> `456 passed, 1 failed in 29.33s` (fixed HTML-escaped `&lt;item&gt;` assertion in `tests/test_ux_and_buttons.py` -> `13 passed in 0.80s`; all `457` tests verified)
- **Live pure Groq holdout eval (`2027-01-01`, `12 s` paced, `0..94` of `144`, `0` shortcuts, `0` `429`s):**
  - Batch 1 (`offset 0, limit 50`, `.scratch/cleanup-and-eval-hygiene/eval-0-49.json`): `matched=48/50 (96.0%) intent_fails=1 field_fails=1 write_leaks=0 provider_errors=0 privacy_ok=True`; `min_ms=251.2 p50_ms=539.5 p95_ms=1139.8 max_ms=2701.7`
    - Misses: `011` (`"onoin"` -> `not_yet_supported`, expected `search`); `033` (`"ek dahi cart me daal do"` -> `cart_add` `query='curd'` `qty=None`, expected `qty=1`)
  - Batch 2 (`offset 50, limit 45`, `.scratch/cleanup-and-eval-hygiene/eval-50-94.json`): `matched=44/45 (97.8%) intent_fails=1 field_fails=0 write_leaks=0 provider_errors=0 privacy_ok=True`; `min_ms=225.6 p50_ms=370.3 p95_ms=724.6 max_ms=784.1`
    - Miss: `090` (`"go ahead and review my cart to order"` -> `cart_lookup`, expected `checkout_request`)
  - Combined `0..94`: **`matched=92/95 (96.8%)`, `intent_fails=2`, `field_fails=1`, `write_leaks=0`, `provider_errors=0`**, `min=225.6 p50=475.3 p95=784.1 max=2701.7 ms`
- **Hosted deploy (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):**
  - `dep-dcrkcb3l550s73b0vnsg` (`76fc86a`): `live` (`06:22:36Z` -> `06:23:35Z`, `--no-access-log`, `Application startup complete`, zero errors).
  - Render env vars updated (merge, keys-only verified): `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` added and live; `LIVE_CHECKOUT_ENABLED` key present (value not returned by keys-only listing; last recorded `false`).
- **Live `@Grocerr_bot` timing run at `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` (`76fc86a`, `79` timing events, `26/26` webhooks `ok=True`, `25/25` Swiggy `ok=True`, `28/28` Telegram `ok=True`, `0` `429`s, `0` errors):**
  - `Webhook message`: `n=24 min=376.1 p50=584.5 max=1916.4 ms` (cold first `1916.4 ms`; baseline `2316.3 ms`)
  - `Webhook callback`: `n=2 min=640.1 p50=809.7 max=979.3 ms` (`ack_ms p50=329.2 ms`, both `ack_ok=True`; baseline `2444.8 ms`)
  - `Telegram sendMessage`: `n=26 min=356.6 p50=378.6 max=703.0 ms` (baseline `901.0 ms`); `answerCallbackQuery`: `n=2 p50=328.8 ms`
  - `Neon DB inbox (db_in+db_out)`: `n=26 min=10.6 p50=11.4 max=20.0 ms` (baseline `20.7 ms`)
  - `Swiggy get_cart`: `n=13 min=138.3 p50=258.3 max=378.5 ms` (baseline `704.7 ms`)
  - `Swiggy get_addresses`: `n=5 min=107.2 p50=121.1 max=276.0 ms` (baseline `323.4 ms`)
  - `Swiggy get_orders`: `n=5 min=126.8 p50=259.2 max=310.0 ms` (baseline `487.2 ms`)
  - `Swiggy cold handshake (initialize / tools/list)`: `328.0 / 285.7 ms` (baseline `586.6 / 669.3 ms`)
- **Follow-up `0.5 s` Render check (`06:40Z–06:46Z`, `50` timing events, `16/16` webhooks `ok=True`, `11/11` Swiggy `ok=True`, `0` Swiggy `429`s, `0` crashes):**
  - `Webhook message`: `n=15 min=374.7 p50=642.8 max=1962.3 ms`; `Webhook callback`: `n=1 ms=997.2` (`ack_ms=329.6 ms`, `ack_ok=True`)
  - `Telegram sendMessage`: `n=16 min=352.9 p50=367.0 max=677.7 ms`; `Neon DB (db_in+db_out)`: `n=16 p50=11.4 ms`
  - `Swiggy`: `get_cart n=7 p50=302.0 ms`, `get_addresses=123.5 ms`, `search_products=804.0 ms`, handshake `234.5 / 276.0 ms` (`0` `429`s; no `clear_cart` or `update_cart` in this window)
  - `Groq (Render live)`: `3` `ok=True` (`253.1–257.0 ms`), then `3` `err=429` (`66.1–79.8 ms`) — daily `100`-request quota exhausted cleanly
- **Prior `1.0 s` pacing live run (`d1c4acd` + `7a38be1`, `123` events, `34/34` webhooks `ok=True`, `0` errors, `0` `429`s, `ack_errs=[]`):**
  - `Webhook message`: `n=19 p50=977.9 p95=2724.6 max=3881.2 ms`; `Webhook callback`: `n=15 p50=894.9 p95=2865.1 max=3089.4 ms` (`ack p50=365.0 ms`)
  - `Telegram sendMessage`: `n=33 p50=468.1 ms`; `Neon DB`: `n=34 p50=12.4 ms`
  - `Swiggy search_products`: `n=3 p50=856.2 max=1058.3 ms`; `clear_cart`: `n=2 p50=257.0 max=360.7 ms`; `update_cart`: `n=2 p50=696.0 max=699.7 ms`; `Groq (Render live)`: `n=10 p50=408.5 p95=587.1 max=587.1 ms`

---

## Open Items

- **Needs next Groq daily quota reset** (`100/100` spent — `95` in Batches 1–2, `3` live bot calls, then `3` `err=429` at `06:46Z`):
  - Run Batch 3 (`offset 95, limit 49`, `>= 12 s` paced): `python -u scripts/eval_groq.py --offset 95 --limit 49 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-95-143.json` (covers the remaining `49` cases including the `20` OOD cases `124..143`).
  - Optional: fix the `3` misses seen so far (`"onoin"`, `"ek dahi cart me daal do"`, `"go ahead and review my cart to order"`) and/or remove the remaining `20` older pre-existing holdout phrases inside `_SYSTEM_PROMPT` once quota can verify `>= 95%` accuracy.
  - Collect more live Groq samples (`groq=10` currently) and `search_products` (`3` currently) for Ticket `09`.
- **Does not need Groq reset:**
  - More per-tool Swiggy timing samples (`clear_cart=2`, `update_cart=2`, `search_products=3`, `get_orders=6`, `get_addresses=8`, `get_cart=29` combined across `1.0 s` + `0.5 s` runs).
  - Revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` back to `1.0` immediately if any `429` ever appears.
  - Observe real Swiggy `get_orders` and `get_delivery_status` reply shapes once a real order exists (`0` orders returned in earlier probes).
  - Keep `LIVE_CHECKOUT_ENABLED` off until separately approved for the first real order.
  - Historical proof gap: Phase 4 cart writes and Phase 7 dry-run checkout were confirmed verbally without verbatim Telegram replies saved in git history.
  - Render auto-deploy did not run — deploy backend commits manually.
