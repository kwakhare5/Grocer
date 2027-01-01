# Handoff — Grocer (Batch 3 Next After Groq Quota Reset)

## Current state (2027-01-01)
- **Git:** `main` and `origin/main` synced at `655f128` (before this trim).
- **Render (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):** live on `76fc86a` (`SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED` key present / last recorded `false`).
- **Vercel:** `https://grocerr.vercel.app/` (`HTTP 200`, `/?state=` → `307` Render `/oauth/callback`).
- **Groq quota:** exhausted (`0/100` daily requests left; `95` spent on eval `0..94` = `92/95`, `96.8%`, `write_leaks=0`).

## Remaining items

### After next Groq daily quota reset
1. **Run Batch 3 (`49` cases, ~10 min, auto-stops on `429`):**
   - Load `GROQ_API_KEY` from untracked `.env.local` in memory (never print it).
   - `python -u scripts/eval_groq.py --offset 95 --limit 49 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-95-143.json`
2. **Optional prompt cleanup:** remove the `20` older holdout phrases inside `_SYSTEM_PROMPT` (`app/conversation.py`) and optionally fix the `3` misses (`"onoin"`, `"ek dahi cart me daal do"`, `"go ahead and review my cart to order"`), then verify live eval stays `>= 95%`.
3. **Combine & clean up:** merge `eval-0-49.json`, `eval-50-94.json`, and `eval-95-143.json` into `STATUS.md` and `docs/test-log.md`; delete `.scratch/cleanup-and-eval-hygiene/` and `.scratch/speed-and-accuracy/` when done.

### Gated / ongoing rules
- Revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` to `1.0` if any Swiggy `429` appears.
- Verify real `get_orders` / `get_delivery_status` shapes once a real order exists (`0` orders so far).
- Keep `LIVE_CHECKOUT_ENABLED` off until separately approved.
- Render auto-deploy did not run — deploy backend commits manually.
