# Handoff — Grocer (Batch 3 Next After Groq Quota Reset)

## Current state (2027-01-01)
- **Git:** `main` and `origin/main` synced at `0636f17` (before recording `095..100`).
- **Render (`grocer-backend`, `srv-dagm3fijnfac73e5iod0`):** live on `76fc86a` (`SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5`, `--no-access-log`, `LIVE_CHECKOUT_ENABLED` key present / last recorded `false`).
- **Vercel:** `https://grocerr.vercel.app/` (`HTTP 200`, `/?state=` → `307` Render `/oauth/callback`).
- **Groq eval (`0..100` of `144`):** **`98/101` (`97.0%`)**, `intent_fails=2`, `field_fails=1`, `write_leaks=0`, `p50=476.9 ms`, `p95=815.5 ms`. Stopped on `429` at case `102/144` (`2027-01-02` after `6` valid calls; exact quota reset unknown).

## Remaining items

### When Groq quota allows
1. **Run remaining `43` cases (`--offset 101 --limit 43`, incl. `20` OOD cases `124..143`, ~9 min, auto-stops on `429`):**
   - Load `GROQ_API_KEY` from untracked `.env.local` in memory (never print it).
   - `python -u scripts/eval_groq.py --offset 101 --limit 43 --pacing 12 --save-json .scratch/cleanup-and-eval-hygiene/eval-101-143.json`
2. **Optional prompt cleanup:** remove the `20` older holdout phrases inside `_SYSTEM_PROMPT` (`app/conversation.py`) and optionally fix the `3` misses (`"onoin"`, `"ek dahi cart me daal do"`, `"go ahead and review my cart to order"`), then verify live eval stays `>= 95%`.
3. **Combine & clean up:** merge `eval-0-49.json`, `eval-50-94.json`, `eval-95-143.json` (`0..100` valid), and `eval-101-143.json` into `STATUS.md`, `docs/test-log.md`, and `README.md`; delete `.scratch/cleanup-and-eval-hygiene/` and `.scratch/speed-and-accuracy/` when done.

### Gated / ongoing rules
- Revert `SWIGGY_MIN_CALL_INTERVAL_SECONDS` from `0.5` to `1.0` if any Swiggy `429` appears.
- Verify real `get_orders` / `get_delivery_status` shapes once a real order exists (`0` orders so far).
- Keep `LIVE_CHECKOUT_ENABLED` off until separately approved.
- Render auto-deploy did not run — deploy backend commits manually.
