# Grocer build plan

Grocer helps shoppers repeat their grocery run over WhatsApp. The signature moment is showing what changed and why when stock, price, or the delivery address changes. The whole approved scope ships in one release. The order below is how we build it, with a walkthrough before each new slice.

## Backend and ownership

One FastAPI app on Render runs incoming web requests and authenticated job requests. Vercel serves the landing page and starts Swiggy Connect. Neon PostgreSQL holds durable state, and QStash wakes the app when work is due. Use disposable local PostgreSQL for development tests.

| Module | Owns | Boundary |
|---|---|---|
| Website and WhatsApp entry | Landing, phone ownership handoff, signed webhook validation, save and acknowledge inbound events | No shopping or payment decisions |
| Accounts | One-time OAuth state and callback, encrypted tokens, refresh and reconnect | Tokens stay server-side. A reconnect never restores an old checkout approval |
| Inbox and jobs | Persist accepted events, process per shopper in accepted order, recover due work | QStash only wakes the backend. A job retry is not permission to repeat an uncertain write |
| Conversation | Understand free text and maintain a temporary shopping draft | Emits validated intent and arguments. No direct Swiggy calls or authority to write |
| Shopping and Swiggy adapter | Select addresses, search, compare cart snapshots, apply approved edits, and read orders | Swiggy is the source of truth for stock, prices, cart, and orders. One cart write at a time per shopper |
| Checkout | Bind a tap to the exact bill, enforce limits, claim the attempt, settle payment or reconcile uncertainty | Never starts a second attempt while a payment or order is unresolved |
| Delivery and outbound messages | Read delivery milestones, send replies and updates, handle uncertain sends and opt-out | Deduplicate known events and do not claim an outcome the provider did not confirm |
| Privacy | Expire chat and delete saved state, with the agreed active-order exception | Minimal data. Separate local test data from the Neon pilot environment |

## Fixed rules and AI

Interpret shopper requests in everyday English across all supported actions. Python validates prefilled sign-in handoffs, button taps, callbacks and jobs as system events. Shoppers never have to type a command, format a message, or remember a code.

Use Groq (openai/gpt-oss-120b) for natural-language requests such as “Make it two, remove the bread, and use my work address.” Send only necessary context. Do not send tokens, OTPs, or raw payment details. The result is a typed suggestion that Python validates. Ask a clear question when the meaning is uncertain. Code, not the model, owns authoritative prices, stock, consent, data deletion, checkout and recovery. GROQ_API_KEY is only needed when the conversation adapter is ready for a real test.

## Build order

1. **Complete account linking.** Walk through the callback before coding. Validate and consume the request once, exchange the code with Swiggy, encrypt credentials, and send the success message only after storing the connection. Exercise these through local PostgreSQL and scripted provider HTTP responses. Define refresh and recovery without repeating an uncertain exchange.
2. **Prove address and search.** Resolve the selected address, show real pack choices, and test preserving the list across address changes. Establish the first free-text intent interface and keep hard rules outside it.
3. **Prove cart and bill.** Read before replacing the cart, handle two quick messages in order, and show what changed and the all-in total. Resolve uncertainty before another cart write.
4. **Prove UPI and recovery.** Enforce a fresh approval, one attempt, the cap, and per-store outcomes. Persist the attempt before the call. Reconcile unclear outcomes before offering a fresh approval. Keep real checkout locked during the build.
5. **Prove status and repeat usage.** Add history, delivery checks, one update per observed milestone, opt-out, reorder, and explicitly saved preferences. Use history for suggestions only after consent.
6. **Finish privacy, support, and pilot readiness.** Prove expiry and deletion, error reporting, cold starts, wake-up recovery, and free-tier headroom. Record simulated and live evidence separately. Karan places the first real order before pilot invites. Measure accurate carts and repeat use.

## How we work together

Before a new slice, show Karan the shopper action, which module owns it, which state changes, what happens when it fails, and the few rules to test. Clarify any new product, security, or schema decisions before coding. After building, show observable behavior, what passed, and what still needs proof. Keep the PRD, technical spec, ticket status, and verification evidence current. Use independent reviewers on sensitive changes.

## Neon and current state

Karan created and authorized the Grocer Neon project. No connection has been made from this chat. Review the proposed schema and connection role before applying any migration. Keep the ten historical migration files intact, keep credentials in environment variables, and never copy customer data into tests. When connection details are configured securely, confirm the intended project and role before any write.

Ticket 1 is in progress. The local number check and preparation of a Swiggy sign-in link work. The callback, encrypted token persistence, WhatsApp delivery, and live integration are pending. Python's cryptography package has been approved for token encryption, but has not been added in this handoff.
