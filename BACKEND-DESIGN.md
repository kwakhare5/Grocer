# Backend design: who does what

This map translates the approved [technical spec](TECHNICAL-SPEC.md) and [product requirements](PRD-REDESIGN.md) into responsibilities. Module names below describe ownership, not necessarily existing files. The backend is one Python/FastAPI application; these are boundaries within it, not separate services.

## What exists today

The local connect handoff is the first working slice. `grocer_backend/app.py` serves the entry points, verifies WhatsApp signatures, and accepts connect messages. `grocer_backend/connect.py` creates and checks single-use, expiring phone-ownership challenges and stores connect attempts for separate processing. This verifies the matching sender locally; it does not connect a Swiggy account. The local worker can now prepare a Swiggy authorization link and save its short-lived request for the verified sender. WhatsApp delivery, the OAuth callback, token exchange and storage, and the shopping flow below are planned. See [STATUS.md](STATUS.md) for current proof.

## Planned ownership

| Responsibility | What it does and where its authority ends |
| --- | --- |
| Connection and authentication | Start the website-to-WhatsApp phone check. Send the Swiggy sign-in link only to the matching sender. Handle OAuth state, PKCE, token exchange, encrypted credentials, and refresh; if refresh fails, ask the shopper to reconnect. The website never owns provider credentials. |
| WhatsApp inbox and worker | Verify incoming requests, save each event once before acknowledging it, and process saved events separately. Preserve accepted order per shopper and allow only one cart change at a time; different shoppers can proceed independently. The inbox records work, but does not itself authorize a shopping action. |
| Conversation | Use Groq through a typed provider interface to understand messages and draft replies; keep a temporary intended-items draft. The Groq API key will be server-side when this is built. The model cannot call Swiggy or approve writes: Python validates and dispatches actions. |
| Shopping and Swiggy integration | Check address, stock, price, and the live cart; handle supported address, shopping, history, and reorder requests. Read the cart before replacing it and pause on outside edits. Swiggy owns the actual cart, prices, order, and payment status; Grocer reports confirmed results or uncertainty. |
| Checkout and payment | Show the complete bill and bind a ten-minute approval to the shopper, exact cart, address, payment choice, and total. Python enforces the ₹1,000 full-checkout cap, a physical WhatsApp button tap, current-cart recheck, and an atomic one-time claim before a Swiggy call. Text cannot approve an order. Reconcile uncertain or pending outcomes before any safe retry; handle stores separately. Live checkout stays locked during development. |
| Jobs and notifications | PostgreSQL owns pending work and due times. QStash supplies authenticated wake-ups, while a recovery job finds missed work; neither grants permission to repeat an uncertain external write. Check delivery and payment at allowed intervals, honor Retry-After, track milestone notifications and opt-outs, and do not blindly resend uncertain notifications. |
| Storage and privacy | PostgreSQL stores necessary application state, encrypted Swiggy credentials, job and approval state, and notification state. Delete chat content after 24 hours and support data deletion and disconnection. During an unresolved order, retain only what is needed to resolve it, then purge it. Swiggy's own records remain separate. |

## Verification boundary

Current verification is local, using synthetic WhatsApp requests and a disposable PostgreSQL database; see [STATUS.md](STATUS.md) for the recorded commands and results. Planned offline tests exercise webhook, connection callback, and job interfaces with scripted or recorded provider responses. No real messages, Swiggy token exchanges, provider writes, or live orders are part of that local verification. Karan performs the first real order after handoff.

## Conversation boundary

Use one typed interpretation boundary for shopper prose, including multi-action requests and references to recent context. Python resolves exact provider entities, applies permissions and fresh reads, and holds the durable write claims. Keep address collection private and validate required details before presenting a confirmation. Advice is produced from confirmed Swiggy facts and cannot write state. See TECHNICAL-SPEC.md for the full contract.
