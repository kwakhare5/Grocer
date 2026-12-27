# Grocer spec

## Goal

Grocer lets people shop on Swiggy Instamart through everyday Telegram chat. Swiggy is the source of truth for products, prices, carts, and orders. Build the simplest real working path first, then improve it one step at a time.

## First working path

For Karan, on a phone or laptop with Telegram:

1. Open the website and start Swiggy sign-in.
2. Finish sign-in and open the Telegram bot from the website.
3. Tap the confirm button in Telegram to link the Swiggy login to that sender.
4. Send a simple request such as "milk".
5. Get one available product with its real name, pack size, and current price.

Use the default saved Swiggy address, or the only saved address. Ask if there is more than one and no default. Explain errors and let the user retry. Never invent products or prices. This first step does not need AI, cart edits, or checkout.

The first pilot is for Karan's Telegram account only. Keep a pending sign-in only in the single server process, expire it within 10 minutes, and require sign-in again if the process restarts. Never save a pending sign-in to the database. Store a confirmed login encrypted. Show one available result, or say none matched and ask for another search. If token refresh fails, ask the user to sign in again. Disconnect requires a confirm tap before deleting the saved login.

Build a fresh website and backend. Reuse existing accounts where suitable. Karan uses his personal Telegram account and creates a bot through BotFather. No phone number needs to be published. The bot token stays secret. Bot chats are not end-to-end encrypted.

## Stack

- Website: Vercel (`https://grocerr.vercel.app/`, registered with Swiggy; `?state=` redirects to Render `/oauth/callback`).
- Backend: Python and FastAPI on Render.
- Storage: Neon PostgreSQL for saved state and encrypted logins. Use a throwaway local PostgreSQL database for tests, never the pilot database.
- Shopping: Swiggy Instamart MCP, called by the backend.
- Messaging: Telegram Bot API. Use local polling for early tests and an HTTPS webhook when hosted.
- Conversation: Groq `openai/gpt-oss-120b`. Python checks its output and decides what runs. Never send addresses, phone numbers, logins, or order history to the AI.

Check existing accounts, hosting, keys, and earlier proof before relying on them. Add only what the current step needs. New packages and database changes require approval.

## Login and safety

- Use Swiggy's OAuth flow with PKCE and the exact registered callback URL. Check state and expiry, block reuse, encrypt logins, and keep codes, tokens, and secrets out of logs.
- Keep pending logins in memory only and block access after expiry. Clear them on a timer without waiting for new requests. A restart clears pending logins. Do not claim Python wipes memory completely.
- Refresh expired tokens when supported. Otherwise ask to sign in again. Check hosted logs before turning on sign-in. On December 20, Karan accepted the unverified Render platform logging risk for his pilot only. This does not prove codes are missing from platform logs and does not apply to other users.
- Link an account only after the current Telegram sender taps confirm. Reject expired or repeated taps. A dropped or failed reconnect must not overwrite an existing login.
- Check the Telegram webhook secret header, allow only the chosen sender, and handle duplicate updates safely. Never retry an action whose result is unknown.
- Avoid saving chat messages, addresses, or product results unless needed. Delete temporary addresses and order data within 24 hours. Keep the encrypted login only until disconnect. Provide a clear way to stop the pilot and delete its login.
- Keep `LIVE_CHECKOUT_ENABLED=false` during the build. Do not change real Swiggy account data or send real Telegram messages without separate approval. Do not change hosted services without approval.
- Real Groq, Neon, and read-only Swiggy MCP checks are approved within the free tier. Use fake inputs where possible, wait at least 12 seconds between live AI tests, and stop if cost or quota is unclear.

## After the first path

Add everyday chat understanding, then read-only cart and bill viewing, then cart edits one step at a time. Clear requests should not need an extra confirmation. Ask when product, quantity, or price is unclear. Show the real updated cart and bill details. Support multiple items, addresses, order history, tracking, reorders, and support where Swiggy allows them. Be honest about unsupported actions.

Before any future order, show the full bill, enforce the default `₹1,000` limit including fees, and require a fresh button tap for that exact cart, address, and total. Any change requires a new review and tap. Block an order if its total cannot be confirmed. Handle unconfirmed payments without sending duplicate orders. Karan separately approves and places the first real order.

## How to work and prove

Follow `BUILD-TICKETS.md` one small step at a time. Check how external services behave before relying on them. Do not build later features early. Test success, failure, expiry, replay, and recovery. Record dated commands and safe outputs in `STATUS.md`, keeping local test results separate from real service results. Never mark a feature done without proof. Ask before paid calls, publishing, deploys, account changes, new packages, database changes, or deleting data.
