# Grocer specification

## Goal

Grocer lets people shop on Swiggy Instamart through everyday WhatsApp conversation. Swiggy is the source of truth for products, prices, carts and orders. Build the simplest real working journey first, then improve it one step at a time.

## First working journey

For Karan, on a phone or laptop with WhatsApp:

1. Open the website and start Swiggy sign-in.
2. Complete sign-in and open WhatsApp from the website.
3. Send the prepared message and tap the confirmation button to link the Swiggy connection to that WhatsApp sender.
4. Send a simple grocery request, such as “milk”.
5. Receive one available product with its real name, pack size and current price.

Use the default saved Swiggy address, or the only saved address; ask if the choice is ambiguous. Explain failures and allow retry. Do not invent products or prices. This milestone does not require AI, cart changes or checkout.

The first pilot is for Karan's chosen WhatsApp sender only. The pending connection expires after 10 minutes. Show one available result; if none matches, say so and ask for another search. If refresh fails, request sign-in again. A disconnect requires confirmation before removing stored credentials.

Build a fresh website and backend; the old local implementation has been removed. Reuse existing accounts where suitable. Karan uses personal WhatsApp as the customer; the handoff must target Grocer's business or test number, not the customer's number. Whether Meta's test setup and free-tier limits fit the pilot remains unverified. Karan permits his number in the pilot website's WhatsApp link; publication still requires separate approval.

## Proposed stack

- Website: Vercel. Karan says `grocerr.vercel.app` is whitelisted for Swiggy MCP; verify the exact registered callback and configuration before enabling sign-in.
- Backend: Python and FastAPI, hosted on Render if the available setup fits.
- Storage: Neon PostgreSQL for necessary durable state and encrypted credentials; use a disposable local PostgreSQL database for tests, never the pilot database.
- Shopping: Swiggy Instamart MCP, called by the backend.
- Messaging: WhatsApp Business through Meta.
- Later conversation: Groq `openai/gpt-oss-120b`; Python validates its output and controls provider calls. Do not send addresses, phone numbers, credentials or order history to the model.

Existing accounts, hosting, credentials and prior evidence must be verified before relying on them. Reuse suitable accounts, but not the existing website or backend implementation; add only what the current step needs. New dependencies and schema changes require approval.

## Connection and safety

- Use Swiggy's actual OAuth flow with PKCE and the exact registered callback. Validate state and expiry, prevent reuse, encrypt credentials, and keep codes, tokens and other secrets out of logs.
- Refresh expired credentials when supported; otherwise ask to reconnect. Verify hosted logging before enabling sign-in. The previous specification records Karan's December 20 acceptance of unverified Render platform logging risk for his pilot only; it does not prove codes are absent from platform logs or apply to other users.
- Link only after the current WhatsApp sender taps the confirmation button. Reject expired or replayed confirmations; an abandoned or failed reconnect must not replace an existing connection.
- Verify Meta webhook signatures and handle duplicate deliveries safely. Do not blindly retry an outbound action whose outcome is uncertain.
- Avoid storing shopping messages, addresses or product results unless needed. Delete temporarily stored addresses and order snapshots within 24 hours. Keep the encrypted connection only until disconnect; provide a way to stop the pilot and remove its credentials.
- Keep `LIVE_CHECKOUT_ENABLED=false` during the build. Do not alter real Swiggy account data or send WhatsApp messages without separate authorization. Do not change hosted services without approval.
- Real Groq, Neon connectivity and read-only Swiggy MCP checks are authorized within the free tier; use synthetic inputs where practical, pace live evaluations at least 25 seconds apart, and stop if cost or quota is uncertain.

## After the first journey

Add everyday language understanding, then read-only cart and bill, then cart changes one step at a time. Clear requests should not need an extra confirmation; ask when product, quantity or price is unclear. Show the actual updated cart and available verified bill details. Support multiple items and, where Swiggy supports them, addresses, order history, tracking, reorders and support. Be honest about unsupported actions.

Before any future order, show a complete verified bill, enforce the default ₹1,000 limit including fees, and require a current physical WhatsApp button tap for the exact cart, address and total. Any relevant change requires a fresh review and tap. Block an order if its total cannot be verified; handle uncertain payment without duplicate writes. Karan separately authorizes and places the first real order.

## Working and proof

Follow `BUILD-TICKETS.md` one small ticket at a time. Check actual provider behavior and existing resources as needed; do not prebuild later features. Use tests for relevant success, failure, expiry, replay and recovery behavior. Record dated commands and redacted results in `STATUS.md` when proof exists, distinguishing synthetic tests from real-provider results. Never claim a feature is done without proof. Ask before paid calls, publishing, deployment, account writes, new dependencies, schema changes or data deletion.
