# Grocer — Test & Benchmark Log (Baseline vs Newest)

Only the **Old baseline** and **Newest** verified runs are kept here. Earlier intermediate runs (Phases 1–8 and mid-rollout steps) are preserved in git history (`git show a80bca5:docs/test-log.md`). No secrets, tokens, or personal data are recorded.

---

## Old — Pre-Optimization Baseline (`2026-12-31`, commit `9714471`)

| Check | Env | Result | Notes |
| :--- | :--- | :--- | :--- |
| Local suite + lint | Disposable PG (`55433`, removed) | `345 passed in 30.02s`; Ruff `All checks passed!` | Non-PII `event=timing` logging added |
| Live Groq eval (36 cases, `12 s` paced) | Real Groq (`6m14s`) | `36/36 (100.0%)`, `write_leaks=0`, `provider_errors=0`, `privacy_ok=True`; Groq `p50=539.6 ms` (`p95=831.3 ms`) | `n=32` Groq calls, `n=4` shortcuts |
| Hosted website & metadata (5 hits each) | Vercel + Swiggy OAuth metadata + Render (`dep-dcqutg59el5s73a9f710`) | `/` `200` (`344.9 ms`), `/?state=` `307` (`184.0 ms`), CSS/JS `167.3–239.6 ms`, Swiggy metadata `200` (`307.6 ms`); Render `live` in `40.1 s` | 0 console errors, 14/14 assets `200` |
| Live `@Grocerr_bot` timing run (`30/30` webhooks `ok=True`, `0` errors) | Render (`9714471`) + real Swiggy + Groq + Neon + Telegram | Msg `p50=2,316.3 ms` (`p95=4,424.9`), tap `p50=2,444.8 ms` (`max=13,267.8`), `sendMessage p50=901.0 ms` (`n=30`), Neon `20.7 ms` (`n=30`), `get_cart 704.7 ms` (`n=13`), `get_addresses 323.4 ms` (`n=4`), `get_orders 487.2 ms` (`n=4`), `search_products 1,071.4 ms` (`n=6`), `update_cart 469.6 ms` (`n=3`), `clear_cart 406.4 ms` (`n=1`), handshake `586.6 / 669.3 ms`, Groq `546.0 ms` (`n=11`) | `LIVE_CHECKOUT_ENABLED=false`; serial `answerCallbackQuery` had one `13.3 s` wait |

---

## Newest — Post-Rollout & Cleanup (`2026-12-31`, commit `7a38be1`)

| Check | Env | Result | Notes |
| :--- | :--- | :--- | :--- |
| Local suite + lint | Disposable PG (`54416`, removed) | `456 passed, 1 failed in 29.33s` → fixed `&lt;item&gt;` HTML assertion (`13 passed in 0.80s`); Ruff `All checks passed!` | All `457` tests verified; stale `bench_local.py`, `eval-batch1.json`, `.worktrees/`, and 10 old branches deleted |
| Groq holdout `--dry-run` (pure `144`-case suite) | Local (0 API calls) | `privacy_check: PASS (corpus_pii=0)`, `duplicate_check: PASS (duplicates=0)`, `shortcut=0`, `groq_pending=144` | Stop-on-`429` added; live run awaits daily quota reset (`8` live calls used after `12/100` check; exact remaining not re-probed) |
| Render live deploy | Render (`dep-dcr31e6q1p3s73brmia0`, manual trigger) | `live` in `48.8 s` (`10:38:48Z` → `10:39:37Z`) | `--no-access-log`, `Application startup complete`; `SWIGGY_MIN_CALL_INTERVAL_SECONDS` unset (`1.0 s` default); `LIVE_CHECKOUT_ENABLED` unchanged |
| Live `@Grocerr_bot` timing run (combined `d1c4acd` + `7a38be1`, `123` events, `34/34` webhooks `ok=True`, `0` errors, `0` `429`s) | Render + real Swiggy + Groq + Neon + Telegram | Msg `p50=977.9 ms` (`n=19`, `p95=2,724.6`), tap `p50=894.9 ms` (`n=15`, `p95=2,865.1`), `sendMessage p50=468.1 ms` (`n=33`), parallel ack `p50=365.0 ms` (`n=15`, `errs=[]`), Neon `12.4 ms` (`n=34`), `get_cart 327.6 ms` (`n=16`), `get_addresses 264.0 ms` (`n=3`), `get_orders 367.6 ms` (`n=1`), `search_products 856.2 ms` (`n=3`), `clear_cart 257.0 ms` (`n=2`), `update_cart 696.0 ms` (`n=2`), handshake `231.6 / 329.2 ms` (`n=2` each), Groq `408.5 ms` (`n=10`) | Webhooks (`34`), Neon (`34`), and `sendMessage` (`33`) crossed `n=30+`; individual Swiggy tools & Groq remain smaller samples |
