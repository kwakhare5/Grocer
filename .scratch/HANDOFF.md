# Handoff — Grocer (`0.5 s` Pacing Live + Pure Eval `0..94` Done; Batch 3 Next After Quota Reset)

## Current state (2027-01-01)
- **Git:** `main` ahead of `origin/main` before pushing `3f33871` + this docs update.
- **Follow-up `0.5 s` Render check (`06:40Z–06:46Z`, `50` timing events, `16/16` webhooks `ok=True`, `11/11` Swiggy `ok=True`, `0` Swiggy `429`s, `0` crashes):** msg `p50=642.8 ms` (`n=15`), tap `997.2 ms` (`ack=329.6 ms`), `sendMessage p50=367.0 ms` (`n=16`), Neon `p50=11.4 ms` (`n=16`), `get_cart p50=302.0 ms` (`n=7`), `get_addresses=123.5 ms`, `search_products=804.0 ms`, handshake `234.5 / 276.0 ms`; Groq `3` `ok` (`253.1–257.0 ms`) then `3` `err=429` (`66.1–79.8 ms`). Live ordering skipped (`LIVE_CHECKOUT_ENABLED` stays `false`).
- **Hosted backend (Render):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`, free plan, `--no-access-log`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, **`SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`**, `LIVE_CHECKOUT_ENABLED` key present — value not returned by keys-only listing, last recorded `false`).
  - **Live on `76fc86a`** (`dep-dcrkcb3l550s73b0vnsg`, `live` `06:22:36Z` → `06:23:35Z`, triggered by env update).
  - **`0.5 s` pacing live run (`79` timing events, `26/26` webhooks `ok=True`, `25/25` Swiggy `ok=True`, `28/28` Telegram `ok=True`, `0` errors, `0` `429`s):** msg `p50=584.5 ms` (`n=24`), tap `p50=809.7 ms` (`n=2`, `ack p50=329.2 ms`), `sendMessage p50=378.6 ms` (`n=26`), Neon `db_in+db_out p50=11.4 ms` (`n=26`), `get_cart p50=258.3 ms` (`n=13`), `get_addresses p50=121.1 ms` (`n=5`), `get_orders p50=259.2 ms` (`n=5`), handshake `328.0 / 285.7 ms`.
  - Prior `1.0 s` run (`d1c4acd` + `7a38be1`, `123` events, `34/34` webhooks `ok=True`, `0` `429`s): covers `search_products=3` (`856.2 ms`), `clear_cart=2` (`257.0 ms`), `update_cart=2` (`696.0 ms`), `groq=10` (`408.5 ms`).
- **Hosted website (Vercel):** `https://grocerr.vercel.app/` (`HTTP 200`, `/?state=` → `307` Render `/oauth/callback`).
- **Pure `144`-case Groq eval (`2027-01-01`, `12 s` paced, `0` shortcuts, `0` `429`s):**
  - Batch 1 (`0..49`, `.scratch/cleanup-and-eval-hygiene/eval-0-49.json`): **`48/50` (`96.0%`)**, `intent_fails=1`, `field_fails=1`, `write_leaks=0`, `provider_errors=0`, `p50=539.5 ms`, `p95=1139.8 ms`, `max=2701.7 ms`.
    - Misses: `011` (`"onoin"` → `not_yet_supported`, expected `search`); `033` (`"ek dahi cart me daal do"` → `cart_add` `query='curd'`, `qty=None`, expected `1`).
  - Batch 2 (`50..94`, `.scratch/cleanup-and-eval-hygiene/eval-50-94.json`): **`44/45` (`97.8%`)**, `intent_fails=1`, `field_fails=0`, `write_leaks=0`, `provider_errors=0`, `p50=370.3 ms`, `p95=724.6 ms`, `max=784.1 ms`.
    - Miss: `090` (`"go ahead and review my cart to order"` → `cart_lookup`, expected `checkout_request`).
  - Combined `0..94`: **`92/95` (`96.8%`)**, `intent_fails=2`, `field_fails=1`, `write_leaks=0`, `provider_errors=0`, `min=225.6 p50=475.3 p95=784.1 max=2701.7 ms`.
- **Groq quota (`2027-01-01` ~12:17 IST):** **exhausted (`0/100`)** — `95` used in Batches 1–2, `3` live `@Grocerr_bot` calls succeeded, then `3` got `err=429` cleanly at `06:46Z`. Wait for next daily reset.

## Remaining items for the next chat

### After next Groq daily quota reset
1. **Run Batch 3 (`49` cases, ~10 min, auto-stops on `429`):**
   - Load `GROQ_API_KEY` from untracked `.env.local` in memory (never print it).
   - `python -u scripts/eval_groq.py --offset 95 --limit 49 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-95-143.json`
   - Covers the final `49` cases including the `20` OOD cases (`124..143`).
2. **Optional prompt cleanup / fixes:**
   - Remove the remaining `20` older pre-existing holdout phrases inside `_SYSTEM_PROMPT` (`app/conversation.py`) and optionally address the `3` misses (`"onoin"`, `"ek dahi cart me daal do"`, `"go ahead and review my cart to order"`), then verify live eval stays `>= 95%` with `0` write leaks.
3. **Optional more Ticket `09` samples:** `clear_cart=2`, `update_cart=2`, `search_products=3`, `get_orders=6`, `get_addresses=8`, `groq=10`, `get_cart=29`.

### Not dependent on Groq quota (gated / later)
1. **Swiggy `0.5 s` safety rule:** revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` back to `1.0` immediately if any `429` appears.
2. **Live Swiggy order/tracking shapes (Phases 5/8):** `get_orders` returned `0` orders in probes; verify real `get_orders` and `get_delivery_status` shapes once a real order exists.
3. **Live checkout & first real order (Phases 7/8 gate):** `LIVE_CHECKOUT_ENABLED` stays `false` until separately approved.
4. **Docs sync & cleanup after Batch 3:** combine `0..143` into `STATUS.md` and `docs/test-log.md` (**Old vs Newest only**); delete or archive untracked `.scratch/cleanup-and-eval-hygiene/` and `.scratch/speed-and-accuracy/` once eval & Ticket `09` close.
5. **Historical verbatim-proof gap:** Phase 4 cart writes and Phase 7 dry-run checkout were confirmed verbally by Karan without verbatim Telegram replies saved in git history.
6. **Deploy note:** Render auto-deploy did not run — deploy backend commits manually.
