# Phase 1: First Telegram product reply

## Outcome

Karan signs in to Swiggy on the fresh website, opens the Telegram bot, taps a confirmation button and sends a grocery request. The bot returns one real available product with its name, pack size and price. Only Karan's selected Telegram user can use the pilot. No AI, cart changes or checkout.

## Ordered checklist

- [x] **Create bot:** Karan created the bot; Telegram `getMe` returned `Bot connection: successful` on 2026-12-21. Keep its token out of chat, source and logs; make real calls only with applicable approval.
- [x] **Prove one local reply:** Use a small local polling flow to receive a message and reply. Restrict access to the selected Telegram user ID. Test errors and duplicate updates with synthetic data; separately authorize real messages. See the dated evidence and limitations in `STATUS.md`.
- [x] **Provider prerequisites:** Registered Swiggy callback (`https://grocerr.vercel.app/` → Render `/oauth/callback`), Telegram webhook, and free-tier hosting are live. On 2026-12-20, Karan accepted the unverified Render platform logging risk for this single-user pilot.
- [x] **Local website:** Build the smallest fresh website with sign-in entry and loading/error states; live hosted sign-in is active at `https://grocerr.vercel.app/`.
- [x] **Swiggy sign-in:** Implement state, PKCE, expiry and replay protection; test with disposable data and authorized read-only Swiggy calls. Real local and hosted sign-in succeeded via `https://grocerr.vercel.app/` → Render `/oauth/callback`.
- [x] **Memory expiry before credentials:** Pending credentials are inaccessible after expiry and cleared by timer without incoming requests; fail closed on restart. Not persisted.
- [x] **Pending connection:** Kept in single-process memory for at most 10 minutes and bound only after confirmation; only the confirmed connection is persisted encrypted in Neon.
- [x] **Telegram handoff:** One-use deep-link reference opens `@Grocerr_bot`; no credentials or addresses in the link.
- [x] **Confirm ownership:** Confirmation button binds only for the allowed Telegram user; wrong users, replay, and expiry rejected.
- [x] **Address:** Default/only address used automatically; ambiguous addresses show buttons and continue search after selection. Verified live.
- [x] **Product:** Returns one real available matching product with name, pack size and price. Verified live in Telegram.
- [x] **Recovery and disconnect:** Refresh with uncertainty marker and confirmed `/disconnect` are built, synthetically tested, and confirmed live in `@Grocerr_bot` on 2026-12-24 (`STATUS.md`).
- [x] **Hosted webhook:** HTTPS Telegram webhook configured on Render with secret header and `grocer_telegram_inbox` deduplication (`--no-access-log` enabled).
- [x] **Online journey:** Verified end-to-end on 2026-12-23 (`STATUS.md`): Vercel → Swiggy OAuth → Render → Neon (`1` connection, `5` `sent`) → Telegram product reply with name, pack size and price.

## Constraints and open decisions

- Use disposable local PostgreSQL for tests; do not modify existing Neon data or migration history without approval. New dependencies and schema changes need approval.
- Telegram bot conversations are not end-to-end encrypted. Minimize sensitive data, protect the bot token and webhook secret, and avoid logging them.
- Telegram retries failed webhooks and keeps pending updates for at most 24 hours; processing must be duplicate-safe. Polling and webhooks cannot be used simultaneously for the same bot. See [Telegram Bot API](https://core.telegram.org/bots/api).
- Keep live ordering turned off (`LIVE_CHECKOUT_ENABLED=false`) and obtain separate approval for account writes, real sends, and deployments.

## Working rule

Take one small ticket at a time: prove it locally first, then deploy useful slices only with approval. Do not mark a feature done without dated proof in STATUS.md.
