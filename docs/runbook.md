# Grocer operations guide

Last updated: 2027-01-02. Keep `LIVE_CHECKOUT_ENABLED=false` until you separately approve real orders. Never put secrets, tokens, or personal data in this file.

## Services

- **Website on Vercel.** `https://grocerr.vercel.app/`. Any `?state=` link redirects to Render `/oauth/callback`. `/privacy` and `/terms` serve static HTML pages.
- **Backend on Render (free plan, single process).** `grocer-backend` (`srv-dagm3fijnfac73e5iod0`) at `https://grocer-backend-qwk4.onrender.com`. Required flags: `--no-access-log`, `GROCER_SINGLE_PROCESS=1`, `WEB_CONCURRENCY=1`, `SWIGGY_MIN_CALL_INTERVAL_SECONDS=0.5` (revert to `1.0` if any Swiggy `429` appears), and `LIVE_CHECKOUT_ENABLED=false`.
- **Database on Neon (free plan).** `Grocer` (`plain-hall-05940457`). Active tables are `grocer_confirmed_connections`, `grocer_telegram_inbox`, and `grocer_checkout_attempts`. Legacy untouched table is `pending_credentials`.
- **Telegram bot.** `@Grocerr_bot`, sending updates to `https://grocer-backend-qwk4.onrender.com/telegram/webhook`.
- **Swiggy sign-in.** Client `swiggy-mcp`, registered callback URL `https://grocerr.vercel.app/`.

## 1. Stop or disconnect

- **Normal disconnect.** Send `/disconnect` to `@Grocerr_bot` and tap **Disconnect**. This deletes the row in `grocer_confirmed_connections` and clears in-memory state.
- **Orders locked.** `app/production.py` requires `LIVE_CHECKOUT_ENABLED=false` at startup and refuses to run if changed.
- **Emergency stop.** In the Render dashboard for `grocer-backend`, suspend the service or set `GROCER_HOSTED_ENABLED=0` and redeploy. To revoke access directly, disconnect from the Swiggy app if available.

## 2. Deploy and rollback

- **Vercel.** Pushes to `main` deploy automatically. Check `/`, `/privacy`, `/terms`, and `/?state=test` (expect HTTP `307` to Render `/oauth/callback`).
- **Render.** Auto-deploy did not run in Phase 6 (`STATUS.md`). Deploy manually in the Render dashboard ("Manual Deploy", latest commit) or with the Render CLI or API.
- **Rollback.** Deploy `9021fe4` (Phase 7 backend) or `67e8355` (Phase 6). No database rollback is needed because `migrations/001`, `002`, and `003` only add tables.
- **Sleep and wake-up.** Render's free plan sleeps after 15 minutes idle. The first message wakes it in about 30 to 60 seconds. In-memory prompts and the selected address reset on sleep or restart.

## 3. Data and cleanup checks

Run these read-only queries in the Neon SQL Editor (`Grocer`) to check table counts:

```sql
SELECT count(*) AS connections FROM grocer_confirmed_connections;
SELECT state, count(*) FROM grocer_telegram_inbox GROUP BY state;
SELECT count(*) AS inbox_older_24h FROM grocer_telegram_inbox WHERE created_at < now() - interval '24 hours';
SELECT status, count(*) FROM grocer_checkout_attempts GROUP BY status;
```

- **Idle cleanup.** Addresses and order details are never stored in Neon. They live in memory only and disappear within 10 minutes or on restart. Old Telegram update IDs (`grocer_telegram_inbox`) and finished checkout attempt rows (`grocer_checkout_attempts`) are deleted automatically on startup and at most once per hour when a new message arrives.

## 4. Keys and secrets

Previously flagged keys in `docs/data-inventory.md`: `GROQ_API_KEY`, `GROCER_WEBHOOK_SECRET`, Render API key, and `GROCER_TELEGRAM_TOKEN`.
- On 2026-12-25, Karan kept these keys for his single-user pilot.
- Rotate them on the provider dashboards if a key may have leaked, or before inviting other users.

## 5. Known pilot limits

- One Telegram user only. There is no account separation or invite flow yet.
- Real Swiggy past-order and tracking replies (`get_orders` and `get_delivery_status`) have not been seen live yet. `get_orders` returned `0` orders during the Phase 5 check.
- Swiggy MCP does not support refunds, cancellations, support chat, or address editing. Grocer directs users to the Swiggy app for those.
- Groq free tier (`openai/gpt-oss-120b`) limits daily requests (`100` per day seen on 2026-12-24). Keep live test runs (`scripts/eval_groq.py`) at least 16 seconds apart (`--pacing 16` default).
- Webhook updates are handled at most once (`grocer_telegram_inbox`), not queued. A crash mid-reply can drop one reply instead of acting twice.
