# Grocer architecture

Grocer is a shopping bot you talk to on WhatsApp. **Python runs the bot and decides what it can do. Groq helps it understand what you typed. Swiggy knows what is actually in stock, in your cart, or ordered.**

The product requirements are in [PRD-REDESIGN.md](PRD-REDESIGN.md). The diagram shows the planned system. [STATUS.md](STATUS.md) records what has actually been tested.

```mermaid
flowchart LR
    Shopper --> Website["Website on Vercel"]
    Shopper <--> WA["WhatsApp"]
    Website --> Python["Python / FastAPI on Render"]
    WA <--> Python
    Python <--> DB["PostgreSQL on Neon"]
    Python <-->|"Shopping intent and reply drafts"| Groq["Groq"]
    Python <-->|"Sign-in, stock, carts, orders"| Swiggy
    QStash -->|"Wake up for scheduled work"| Python
```

## What each part does

| Part | Job |
| --- | --- |
| Website / Vercel | Starts the WhatsApp number check and receives the browser returning from Swiggy sign-in. |
| WhatsApp / Meta | Carries the shopper's messages and button taps to Grocer, and delivers replies. |
| Python / FastAPI | Receives requests, verifies signatures, decides which action is allowed, calls providers, saves results, and handles failures. The redesign will run on a separate Render service during testing. |
| PostgreSQL / Neon | Remembers pending work and saved state across restarts. The pilot plan uses Neon. Development tests use disposable local PostgreSQL. |
| Groq | Runs the planned language model, `openai/gpt-oss-120b`, to understand free text and draft replies. |
| Swiggy | Owns sign-in and is the source of truth for addresses, stock, prices, carts, orders, and payment status. |
| QStash | Wakes Python when work is due. PostgreSQL records what work is due. |

## When Python uses AI

The local shopper worker routes address collection, confirmations and supported cart changes in Python. Private address replies stay out of Groq. When an address reply includes a clearly separate product search, only the cleared product fragment goes to Swiggy. A short unfamiliar product name can be previewed for a one-time search tap.

Both the worker and Groq adapter check a limited public vocabulary before sending a message for interpretation. The adapter uses the server's `GROQ_API_KEY`. It sends the cleared turn without the sender, saved addresses or conversation history. Model suggestions are untrusted. Python checks references against the message, handles supported reads and composes the reply from provider results. A model response cannot authorize a write. This implementation covers a subset of the planned conversation patterns.

Python validates the website's prefilled ownership handoff. The shopper sends it as provided without reading or retyping a token. Sign-in callbacks, signatures, expiries, known button taps, checkout limits, and privacy rules use fixed code. For checkout, Python checks the exact bill, the ₹1,000 total cap, and a fresh WhatsApp tap before claiming a single attempt. **Account linking needs no Groq key.**

## What lives inside Python

| Module | What it owns |
| --- | --- |
| Entry points | Accept website requests and signed WhatsApp events. Save accepted events before acknowledging them. |
| Accounts | Verify the WhatsApp sender, prepare the Swiggy link, handle the return from Swiggy, and store encrypted credentials. Refresh the session or ask the shopper to reconnect. |
| Inbox and jobs | Process saved events in order for each shopper, recover missed work, and allow only one cart write at a time for that shopper. |
| Conversation | Interpret free text and remember the shopper's temporary intended list. Pass proposed actions to Python's fixed rules. |
| Shopping and Swiggy adapter | Resolve the address, check stock and prices, compare the intended list with the actual cart, and perform allowed Swiggy operations. |
| Checkout | Show the complete bill, validate the exact approval, and check uncertain payment or order outcomes before another attempt is allowed. |
| Delivery and outbound messages | Report confirmed status, send each reported milestone once, and honor opt-outs. |
| Privacy | Expire chat after 24 hours and handle deletion. During an unresolved order, keep only what is needed to resolve it, then remove it. |

The first pieces are already in [app.py](grocer_backend/app.py), [connect.py](grocer_backend/connect.py), and [swiggy_oauth.py](grocer_backend/swiggy_oauth.py). They handle the website request, the signed connect message, the sender check, sign-in link preparation, and the locally tested callback. The rest of the table describes planned behavior. See [BACKEND-DESIGN.md](BACKEND-DESIGN.md) and [TECHNICAL-SPEC.md](TECHNICAL-SPEC.md) for details.

## What you can see today

- **Local preview.** The website can prepare a WhatsApp message. The tests submit a simulated signed message to FastAPI and show that only the matching sender gets a Swiggy sign-in link prepared. Local tests can also exercise sending the link and confirmation through scripted WhatsApp responses. [Local setup](README.md#local-whatsapp-handoff) · [Recorded proof](STATUS.md)
- **First live demo.** Once there is an approved test WhatsApp number, Meta configuration, a publicly reachable HTTPS webhook, and an outbound sender, we can prove the first round trip on your phone. Send the connect code and see Grocer reply with the Swiggy link. That demo does not require Groq or a real order.
- **Complete sign-in demo.** After the callback and encrypted storage pass local tests and the live setup is approved, sign in with Swiggy and see the confirmation in WhatsApp. Shopping and checkout come in later slices.

## The callback and the next build slice

The callback is now tested locally. Swiggy sends a one-time code back to the approved website URL. Python matches the returned state to the verified shopper, claims it once, and exchanges the code with Swiggy. Python saves the encrypted credentials before showing confirmation in the browser. With WhatsApp configured, it also queues confirmation for the worker. If the exchange times out and may have reached Swiggy, ask for a fresh sign-in instead of repeating it. Test those outcomes with disposable PostgreSQL and scripted provider responses before trying the live journey.
