# 02: Route Telegram messages through interpretation

**What to build:** Connect validated **Interpretation** into the Telegram shopping flow so normal chat messages are understood before calling Swiggy, while keeping **Grounded Reply** formatting deterministic in Python (1 verified product, no second AI call) and keeping slash commands (`/start`, `/disconnect`) completely outside Groq.

**Blocked by:** 01: Groq interpretation and validation boundary

**Status:** done

- [x] A valid `search` **Interpretation** runs the existing read-only **Product Lookup** (preserving address selection buttons and the 25-second Swiggy pacing guard) and returns a single verified **Grounded Reply** (`Name — Pack — ₹Price`).
- [x] `clarify` returns the validated short clarifying question without calling Swiggy.
- [x] `write_blocked` returns an honest fixed reply that cart/order changes are not enabled yet without calling Swiggy.
- [x] `not_yet_supported` returns an honest fixed reply that checking carts, bills, orders, or tracking is not available yet without calling Swiggy.
- [x] `chat_help` returns a concise honest help/greeting reply without calling Swiggy.
- [x] Privacy-blocked messages and Groq provider failures return distinct honest replies without calling Swiggy and never blindly pass raw text to product search.
- [x] Slash commands (`/start`, `/disconnect`, and any leading-`/` text) bypass Groq completely.
- [x] End-to-end webhook and shopping tests with disposable local PostgreSQL and HTTP boundary fakes cover all outcomes, including zero Swiggy calls on non-search/failure outcomes and zero Groq calls on slash commands.
- [x] Targeted pytest suite and Ruff pass.
