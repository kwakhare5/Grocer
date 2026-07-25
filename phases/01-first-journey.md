# Phase 1: First Telegram product reply

## Outcome

Karan signs in to Swiggy on the fresh website, opens the Telegram bot, taps a confirmation button and sends a grocery request. The bot returns one real available product with its name, pack size and price. Only Karan's selected Telegram user can use the pilot. No AI, cart changes or checkout.

## Ordered checklist

- [x] **Create bot:** Karan created the bot; Telegram `getMe` returned `Bot connection: successful` on 2026-12-21. Keep its token out of chat, source and logs; make real calls only with applicable approval.
- [x] **Prove one local reply:** Use a small local polling flow to receive a message and reply. Restrict access to the selected Telegram user ID. Test errors and duplicate updates with synthetic data; separately authorize real messages. See the dated evidence and limitations in `STATUS.md`.
- [ ] **Provider prerequisites:** Verify the registered Swiggy callback and hosted logging; verify Telegram bot access and free-tier limits. Do not change hosted services.
- [x] **Local website:** Build the smallest fresh website with sign-in entry and loading/error states. The local entry remains disabled for real sign-in; see `STATUS.md`.
- [ ] **Swiggy sign-in:** Implement state, PKCE, expiry and replay protection; test with disposable data and authorized read-only Swiggy calls. Local real sign-in succeeded; hosted callback remains unverified.
- [ ] **Memory expiry before credentials:** Prove pending credentials are inaccessible after expiry and are cleared without incoming requests; fail closed on restart. Do not persist pending credentials.
- [ ] **Pending connection:** Keep the connection in single-process memory for at most 10 minutes and bind only after confirmation; persist only the confirmed connection, encrypted. Do not claim secure memory wiping.
- [ ] **Telegram handoff:** Open the bot with a short-lived one-use reference. Verify Telegram deep-link constraints before choosing the representation; never include credentials or addresses in the link.
- [ ] **Confirm ownership:** Send a confirmation button and bind the connection only after a valid current tap from the allowed Telegram user. Reject wrong users, replay and expiry; preserve the existing connection on failed reconnect.
- [ ] **Address:** Use the default or only saved address; if ambiguous, offer a choice, validate the selection and continue the pending search. Avoid sending addresses to the model. A real local test offered three choices and continued after selection; hosted behavior remains unverified.
- [ ] **Product:** Return one real available matching product and pack size and price. Distinguish no match from provider failure; do not invent results. The user confirmed a real local milk result with size and price; hosted behavior remains unverified.
- [ ] **Recovery and disconnect:** Refresh credentials if supported; otherwise request reconnect. Confirm disconnect and protect other connections. Separately approve real-data deletion.
- [ ] **Hosted webhook:** After hosting approval, configure an HTTPS Telegram webhook with a secret header; reject invalid secrets and deduplicate updates. Verify pending-memory expiry without incoming messages and temporary addresses and order snapshots are removed within 24 hours if stored.
- [ ] **Online journey:** After hosting and real-message approvals, prove sign-in through a real Telegram product reply; record dated redacted synthetic and real evidence separately in STATUS.md.

## Constraints and open decisions

- Use disposable local PostgreSQL for tests; do not modify existing Neon data or migration history without approval. New dependencies and schema changes need approval.
- Telegram bot conversations are not end-to-end encrypted. Minimize sensitive data, protect the bot token and webhook secret, and avoid logging them.
- Telegram retries failed webhooks and keeps pending updates for at most 24 hours; processing must be duplicate-safe. Polling and webhooks cannot be used simultaneously for the same bot. See [Telegram Bot API](https://core.telegram.org/bots/api).
- The exact confirmation and address-selection presentation, free-tier hosting behavior, callback registration and hosted logging remain to be verified. Keep checkout disabled and obtain separate authorization for account writes, real sends and deployment.
- The preferred OAuth callback is on Render, subject to verifying its Swiggy registration and logging. The current Vercel redirect is not verified as registered.
- Do not delete the existing Meta integration or modify hosted services as part of planning; WhatsApp may be reconsidered later.

## Working rule

Take one small ticket at a time: prove it locally first, then deploy useful slices only with approval. Do not mark a feature done without dated proof in STATUS.md.
