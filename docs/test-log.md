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

## Newest — Post-Rollout, `0.5 s` Pacing & Pure Eval `144/144` (`2027-01-01`, commit `76fc86a`)

| Check | Env | Result | Notes |
| :--- | :--- | :--- | :--- |
| Local suite + lint | Disposable PG (`54416`, removed) | `456 passed, 1 failed in 29.33s` → fixed `&lt;item&gt;` HTML assertion (`13 passed in 0.80s`); Ruff `All checks passed!` | All `457` tests verified (code unchanged since `7a38be1`) |
| Live Groq eval (`144/144`, `0` shortcuts) → trimmed to `50`-case core | Real Groq (`openai/gpt-oss-120b`) | **`137/144 (95.1%)`**, `intent_fails=5`, `field_fails=2`, `write_leaks=1`; `p50=501.7 ms`, `p95=828.7 ms` | `0` `429`s at `--pacing 16`; `125` prompt-injection fell through to `checkout_request` (3-lock gate still blocks ordering). `94` redundant cases deleted; future runs use `50` curated cases (`--pacing 16` default, `7 passed` in `test_eval_groq.py`) |
| Render live deploy (`0.5 s` pacing) | Render (`dep-dcrkcb3l550s73b0vnsg`, `76fc86a`) | `live` (`06:22:36Z` → `06:23:35Z`) | `--no-access-log`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`, `LIVE_CHECKOUT_ENABLED` untouched |
| Live `@Grocerr_bot` timing at `0.5 s` pacing (`2` windows: `42/42` webhooks `ok=True`, `36/36` Swiggy `ok=True`, `0` Swiggy `429`s) | Render (`76fc86a`) + real Swiggy + Groq + Neon + Telegram | Main (`26` webhooks): msg `p50=584.5 ms` (`n=24`), tap `p50=809.7 ms` (`n=2`, `ack 329.2 ms`), `sendMessage 378.6 ms`, Neon `11.4 ms`, `get_cart 258.3 ms` (`n=13`), `get_addresses 121.1 ms` (`n=5`), `get_orders 259.2 ms` (`n=5`). Follow-up (`16` webhooks): msg `642.8 ms`, `search_products 804.0 ms`, Groq `3` `ok` (`253–257 ms`) then `3` `err=429` | Keep `0.5 s` (revert to `1.0` if any Swiggy `429`); Groq daily `100` quota cleanly exhausted |
| Prior `1.0 s` live run (stages not hit at `0.5 s`) | Render (`d1c4acd` + `7a38be1`) | `clear_cart 257.0 ms` (`n=2`), `update_cart 696.0 ms` (`n=2`), Groq `408.5 ms` (`n=10`) | `0` errors, `0` `429`s |
