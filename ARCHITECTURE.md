# Grocer architecture

Grocer is a shopping bot you talk to on WhatsApp. **Python runs the bot and decides what it can do. Groq helps it understand what you typed. Swiggy knows what is actually in stock, in your cart, or ordered.**

The product requirements are in [PRD-REDESIGN.md](PRD-REDESIGN.md). The diagram shows how the redesign is deployed. [STATUS.md](STATUS.md) records what has actually been tested.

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
| Python / FastAPI | Receives requests, verifies signatures, decides which action is allowed, calls providers, saves results, and handles failures. The redesign runs on a separate Render preview service. |
| PostgreSQL / Neon | Remembers pending work and saved state across restarts. The pilot plan uses Neon. Development tests use disposable local PostgreSQL. |
| Groq | Runs the planned language model, `openai/gpt-oss-120b`, to understand free text and draft replies. |
| Swiggy | Owns sign-in and is the source of truth for addresses, stock, prices, carts, orders, and payment status. |
| QStash | Wakes Python when work is due. PostgreSQL records what work is due. |

## When Python uses AI

The local shopper worker routes address collection, confirmations and supported cart changes in Python. Private address replies stay out of Groq. When an address reply includes a clearly separate product search, only the cleared product fragment goes to Swiggy. A short unfamiliar product name can be previewed for a one-time search tap.

The isolated shared-shopping path screens text locally before sending it to Groq. The system prompt defines the interpretation task, and Groq can understand the shopper's own wording. A small typed response carries intent, references, counts, conditions, and uncertainty. Python checks it against the message and current Swiggy state, enforces permission and confirmation, and builds replies from provider results. The existing preview route still has its earlier public-word filter. See [STATUS.md](STATUS.md) for the qualification gap.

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

Start at [app.py](grocer_backend/app.py) for entry points, [addresses.py](grocer_backend/addresses.py) for shopping and [scheduled_recovery.py](grocer_backend/scheduled_recovery.py) for the signed wake. See [TECHNICAL-SPEC.md](TECHNICAL-SPEC.md) for the conversation and safety rules and [STATUS.md](STATUS.md) for verified progress.
