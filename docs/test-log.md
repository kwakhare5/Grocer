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

## Newest — Post-Rollout, `0.5 s` Pacing & Pure Eval `0..94` (`2027-01-01`, commit `76fc86a`)

| Check | Env | Result | Notes |
| :--- | :--- | :--- | :--- |
| Local suite + lint | Disposable PG (`54416`, removed) | `456 passed, 1 failed in 29.33s` → fixed `&lt;item&gt;` HTML assertion (`13 passed in 0.80s`); Ruff `All checks passed!` | All `457` tests verified (code unchanged since `7a38be1`) |
| Live Groq eval (`0..94` of `144`, `12 s` paced, `0` shortcuts) | Real Groq (`openai/gpt-oss-120b`, ~18m40s across 2 batches) | **`92/95 (96.8%)`**, `intent_fails=2`, `field_fails=1`, `write_leaks=0`, `provider_errors=0`, `0` `429`s; `min=225.6 p50=475.3 p95=784.1 max=2701.7 ms` | Batch 1 `48/50 (96.0%)`, Batch 2 `44/45 (97.8%)`; Batch 3 (`95..143`) awaits next quota reset |
| Render live deploy (`0.5 s` pacing) | Render (`dep-dcrkcb3l550s73b0vnsg`, `76fc86a`) | `live` (`06:22:36Z` → `06:23:35Z`) | `--no-access-log`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`, `LIVE_CHECKOUT_ENABLED` untouched |
| Live `@Grocerr_bot` timing run at `0.5 s` pacing (`79` events, `26/26` webhooks `ok=True`, `0` errors, `0` `429`s) | Render (`76fc86a`) + real Swiggy + Neon + Telegram | Msg `p50=584.5 ms` (`n=24`, cold max `1,916.4`), tap `p50=809.7 ms` (`n=2`, `ack p50=329.2 ms`), `sendMessage p50=378.6 ms` (`n=26`), Neon `11.4 ms` (`n=26`), `get_cart 258.3 ms` (`n=13`), `get_addresses 121.1 ms` (`n=5`), `get_orders 259.2 ms` (`n=5`), handshake `328.0 / 285.7 ms` | `25/25` Swiggy `ok=True`, `0` `429`s; keep `0.5 s`, revert to `1.0` if any `429` occurs |
| Follow-up `0.5 s` check (`06:40Z–06:46Z`, `50` events, `16/16` webhooks `ok=True`, `0` Swiggy `429`s) | Render (`76fc86a`) + real Swiggy + Groq + Neon + Telegram | Msg `p50=642.8 ms` (`n=15`), tap `997.2 ms` (`ack=329.6 ms`), `sendMessage 367.0 ms` (`n=16`), Neon `11.4 ms` (`n=16`), `get_cart 302.0 ms` (`n=7`), `get_addresses 123.5 ms`, `search_products 804.0 ms`, Groq `3` `ok` (`253–257 ms`) then `3` `err=429` (`66–80 ms`) | `11/11` Swiggy `ok=True`, `0` Swiggy `429`s; daily Groq `100` quota cleanly exhausted (`0` crashes) |
| Prior `1.0 s` live run (`d1c4acd` + `7a38be1`, `123` events, `34/34` webhooks `ok=True`, `0` errors, `0` `429`s) | Render + real Swiggy + Groq + Neon + Telegram | Msg `p50=977.9 ms` (`n=19`), tap `p50=894.9 ms` (`n=15`, `ack p50=365.0 ms`), `sendMessage 468.1 ms` (`n=33`), Neon `12.4 ms` (`n=34`), `search_products 856.2 ms` (`n=3`), `clear_cart 257.0 ms` (`n=2`), `update_cart 696.0 ms` (`n=2`), Groq `408.5 ms` (`n=10`) | Covers `search_products`, `clear_cart`, `update_cart`, and live Render Groq not hit in the `0.5 s` shortcut-only run |
