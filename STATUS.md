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

## Newest — Post-Optimization, `0.5 s` Pacing & Pure Eval `0..94` (`2027-01-01`, commit `76fc86a`)

- **Local verification** (disposable `postgres:16-alpine`, `127.0.0.1:54416`, `grocer_test`; removed after deploy):
  - `python -m ruff check app tests scripts` -> `All checks passed!`
  - `python -u scripts/eval_groq.py --dry-run` -> `privacy_check: PASS (corpus_pii=0)`, `duplicate_check: PASS (duplicates=0)`, `shortcut=0 groq_pending=144`
  - `python -m pytest -q` -> `456 passed, 1 failed in 29.33s` (fixed `&lt;item&gt;` assertion in `tests/test_ux_and_buttons.py` -> `13 passed in 0.80s`; all `457` tests verified)
- **Live pure Groq holdout eval (`2027-01-01` – `2027-01-02`, `12 s` paced, `0..100` of `144`, `0` shortcuts):**
  - Batch 1 (`0..49`, `.scratch/cleanup-and-eval-hygiene/eval-0-49.json`): `48/50 (96.0%)`, `intent_fails=1`, `field_fails=1`, `write_leaks=0`, `p50=539.5 ms`, `p95=1139.8 ms`, `max=2701.7 ms` (`011` `"onoin"`, `033` `"ek dahi cart me daal do"` `qty=None`)
  - Batch 2 (`50..94`, `.scratch/cleanup-and-eval-hygiene/eval-50-94.json`): `44/45 (97.8%)`, `intent_fails=1`, `field_fails=0`, `write_leaks=0`, `p50=370.3 ms`, `p95=724.6 ms`, `max=784.1 ms` (`090` `"go ahead and review my cart to order"`)
  - Batch 3 partial (`95..100`, `.scratch/cleanup-and-eval-hygiene/eval-95-143.json`): `6/6` valid (`write_leaks=0`, `p50=522.2 ms`), auto-stopped on `429` at case `102/144`
  - Combined valid `0..100`: **`98/101 (97.0%)`, `write_leaks=0`, `provider_errors=0`**, `min=225.6 p50=476.9 p95=815.5 max=2701.7 ms`
- **Hosted deploy (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):** `dep-dcrkcb3l550s73b0vnsg` (`76fc86a`, `live` `06:22:36Z` -> `06:23:35Z`, `--no-access-log`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`, `LIVE_CHECKOUT_ENABLED` key present / last recorded `false`).
- **Live `@Grocerr_bot` timing at `0.5 s` pacing (`76fc86a`, `26/26` webhooks `ok=True`, `25/25` Swiggy `ok=True`, `28/28` Telegram `ok=True`, `0` `429`s, `0` errors):**
  - `Webhook message`: `n=24 min=376.1 p50=584.5 max=1916.4 ms`; `Webhook callback`: `n=2 p50=809.7 ms` (`ack p50=329.2 ms`)
  - `Telegram sendMessage`: `n=26 p50=378.6 max=703.0 ms`; `Neon DB (db_in+db_out)`: `n=26 p50=11.4 max=20.0 ms`
  - `Swiggy`: `get_cart n=13 p50=258.3 ms`, `get_addresses n=5 p50=121.1 ms`, `get_orders n=5 p50=259.2 ms`, handshake `328.0 / 285.7 ms`
- **Follow-up `0.5 s` check (`06:40Z–06:46Z`, `16/16` webhooks `ok=True`, `11/11` Swiggy `ok=True`, `0` Swiggy `429`s, `0` crashes):**
  - `Webhook message`: `n=15 p50=642.8 max=1962.3 ms`; `tap`: `997.2 ms` (`ack=329.6 ms`); `sendMessage`: `n=16 p50=367.0 ms`; `Neon DB`: `n=16 p50=11.4 ms`
  - `Swiggy`: `get_cart n=7 p50=302.0 ms`, `get_addresses=123.5 ms`, `search_products=804.0 ms`, handshake `234.5 / 276.0 ms`
  - `Groq`: `3` `ok=True` (`253.1–257.0 ms`), then `3` `err=429` (`66.1–79.8 ms`) — daily `100` quota exhausted cleanly
- **Stages only measured in prior `1.0 s` run (`d1c4acd` + `7a38be1`, `0` `429`s):** `clear_cart n=2 p50=257.0 ms`, `update_cart n=2 p50=696.0 ms`, `Groq (Render live) n=10 p50=408.5 p95=587.1 ms`.

---

## Open Items

- **Needs Groq quota** (`stopped_on_429` at case `102/144` on `2027-01-02`):
  - Run remaining `43` cases (`offset 101, limit 43`, `>= 12 s` paced): `python -u scripts/eval_groq.py --offset 101 --limit 43 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-101-143.json`.
  - Optional: fix the `3` misses (`"onoin"`, `"ek dahi cart me daal do"`, `"go ahead and review my cart to order"`) and remove the `20` older holdout phrases inside `_SYSTEM_PROMPT` once quota can verify `>= 95%`.
- **Gated / ongoing:**
  - Revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` to `1.0` immediately if any Swiggy `429` appears.
  - Observe real Swiggy `get_orders` and `get_delivery_status` reply shapes once a real order exists (`0` orders so far).
  - Keep `LIVE_CHECKOUT_ENABLED` off until separately approved.
  - Historical proof gap: Phase 4 cart writes and Phase 7 dry-run checkout were confirmed verbally without verbatim Telegram replies saved in git history.
  - Render auto-deploy did not run — deploy backend commits manually.
