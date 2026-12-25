# Grocer Operations Runbook (Single-User Pilot)

Last updated: 2026-12-25. Keep `LIVE_CHECKOUT_ENABLED=false` until you separately approve enabling live orders. Never put secrets, tokens, or personal data in this file.

## Services

- **Website (Vercel):** `https://grocerr.vercel.app/` (`?state=` redirects to Render `/oauth/callback`; `/privacy` and `/terms` rewrite to static HTML)
- **Backend (Render, free plan, single process):** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`), `https://grocer-backend-qwk4.onrender.com`
  - Required safety flags: `--no-access-log`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, `LIVE_CHECKOUT_ENABLED=false`
- **Database (Neon, free plan):** `Grocer` (`plain-hall-05940457`)
  - Active tables: `grocer_confirmed_connections`, `grocer_telegram_inbox`, `grocer_checkout_attempts`
  - Legacy table (untouched): `pending_credentials`
- **Telegram bot:** `@Grocerr_bot` (webhook -> `https://grocer-backend-qwk4.onrender.com/telegram/webhook`)
- **Swiggy OAuth:** client `swiggy-mcp`, registered callback `https://grocerr.vercel.app/`

## 1. Stop / Disconnect immediately

- **Unlink Swiggy (normal):** Send `/disconnect` to `@Grocerr_bot` and tap **Disconnect**. This deletes the row in `grocer_confirmed_connections` and clears in-memory state.
- **Stop orders (already locked):** `app/production.py` forces `LIVE_CHECKOUT_ENABLED=false` at startup and refuses to boot if set to anything else.
- **Emergency stop (bot unresponsive):** In the Render dashboard for `grocer-backend`, suspend the service or set `GROCER_HOSTED_ENABLED=0` and redeploy. To revoke OAuth access directly, disconnect from the Swiggy app / account settings if available.

## 2. Deploy & Rollback

- **Vercel (website):** Pushes to `main` deploy automatically. Check `/`, `/privacy`, `/terms`, and `/?state=test` (expect `307` to Render `/oauth/callback`).
- **Render (backend):** Auto-deploy hook did not fire during Phase 6 (`STATUS.md`); deploy manually via the Render dashboard ("Manual Deploy" -> Deploy latest commit) or Render CLI/API.
- **Rollback:** Deploy the previous known-good commit on Render (`9021fe4` for Phase 7 backend, or `67e8355` for Phase 6). No database rollback is needed because `migrations/001`, `002`, and `003` are additive.
- **Cold starts:** Render free tier sleeps after 15 minutes idle. The first Telegram message or HTTP call wakes it in ~30–60 seconds; in-memory prompts and **Active Address** reset on sleep/restart.

## 3. Data & Cleanup Checks (Read-Only)

Run these in the Neon SQL Editor (`Grocer`) when checking health:

```sql
SELECT count(*) AS connections FROM grocer_confirmed_connections;
SELECT state, count(*) FROM grocer_telegram_inbox GROUP BY state;
SELECT count(*) AS inbox_older_24h FROM grocer_telegram_inbox WHERE created_at < now() - interval '24 hours';
SELECT status, count(*) FROM grocer_checkout_attempts GROUP BY status;
```

- **Idle cleanup limit:** Addresses and order snapshots are never stored in Neon (memory-only, gone in ≤ 10 min or on restart). Numeric Telegram update IDs (`grocer_telegram_inbox`) and terminal checkout attempt rows (`grocer_checkout_attempts`) purge automatically on server startup/wake-up and at most once per hour when a new message arrives.

## 4. Keys & Secret Hygiene

Previously flagged keys (`docs/data-inventory.md`): `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, `GROCER_TELEGRAM_TOKEN`.
- Pilot decision (2026-12-25): Kept for Karan's single-user pilot; no unapproved changes or sharing.
- **Rotate on provider dashboards** if any key is ever suspected exposed, or before inviting other users / turning on multi-user access.

## 5. Known Pilot Limits

- Single Telegram owner only (no account separation or invitations).
- Real Swiggy past-order and tracking reply shapes (`get_orders`, `get_delivery_status`) have not yet been observed live (`get_orders` returned `0` orders during the Phase 5 probe).
- Swiggy MCP does not provide refunds, order cancellation, support chat, or address editing — Grocer hands those off honestly to the Swiggy app.
- Groq free tier (`openai/gpt-oss-120b`) caps daily requests (`100 RPD` observed on 2026-12-24). Live eval (`scripts/eval_groq.py`) must stay paced `>= 12s` apart.
- Webhook processing is at-most-once (`grocer_telegram_inbox`), not a durable queue; a crash mid-reply can drop one reply rather than double-acting.
