# Natural Conversation (Phase 2)

## Problem Statement

Grocer currently only accepts bare product words such as `milk`. Everyday Telegram messages — questions about price or availability (*"how much is curd?"*, *"is 1L Amul milk available?"*), soft requests (*"I need bread"*), Indian/Hinglish terms (*"doodh"*, *"paneer"*), vague or multi-item requests (*"something cold"*, *"milk and bread"*), greetings, cart questions, or write requests (*"add 2 eggs to cart"*) — are sent straight to Swiggy product search as raw text. That produces confusing results and cannot honestly distinguish safe read lookups from actions that are not built or not allowed yet.

## Solution

Add a single-turn Groq **Interpretation** step (`openai/gpt-oss-120b`) before Swiggy search. Every normal Telegram message is classified into one of five validated outcomes: **Product Lookup**, **Clarification**, **Blocked Write**, **Unsupported Read**, or **Chat Help**. Python validates every model output strictly, never lets the model call Swiggy or invent prices, blocks obvious phone numbers and emails from leaving to the model, and returns a **Grounded Reply** formatted directly from real Swiggy data (or an honest retry/refusal message).

## User Stories

1. As a shopper, I want to ask natural availability questions like *"is Amul Taaza 1L available?"*, so that I can look up a product without typing bare keywords.
2. As a shopper, I want to ask price questions like *"how much is curd?"*, so that I get the current verified price from Swiggy.
3. As a shopper, I want to ask quantity/pack questions like *"how many eggs in a pack?"*, so that it runs a read-only **Product Lookup** instead of being blocked as a cart change.
4. As a shopper, I want soft statements like *"I need milk"* or *"can you get me bread?"*, so that Grocer looks up the product helpfully without attempting any cart write.
5. As a shopper, I want common Indian/Hinglish terms and minor typos like *doodh*, *dahi*, *atta*, *paneer*, or *amul taza*, so that Grocer normalizes them into a clean English Swiggy search term and replies in simple English.
6. As a shopper, I want vague requests like *"something cold"* or *"breakfast"*, so that Grocer returns a **Clarification** asking what item I want instead of running a bad Swiggy search.
7. As a shopper, I want multi-item requests like *"milk and bread"*, so that Grocer returns a **Clarification** asking which single item to look up first without triggering multiple slow Swiggy calls.
8. As a shopper, I want explicit cart, order, or account edit requests like *"add 2 milk to cart"*, *"remove butter"*, *"buy bread"*, *"checkout"*, or *"reorder"*, so that Grocer returns a **Blocked Write** stating honestly that cart and order changes are not enabled yet.
9. As a shopper, I want read requests for features not built yet like *"show my cart"*, *"what is my bill?"*, *"order history"*, or *"track my order"*, so that Grocer returns an **Unsupported Read** stating honestly that those checks are not available yet.
10. As a shopper, I want greetings, thanks, and help questions like *"hi"* or *"what can you do?"*, so that Grocer returns a **Chat Help** reply without making a Swiggy call.
11. As a shopper, I want every product answer to be a **Grounded Reply** showing one available Swiggy product with its real name, pack size, and current price, so that no product or price is ever hallucinated.
12. As a shopper, I want slash commands (`/start`, `/disconnect`) to keep working directly in Python, so that connection and disconnect controls never depend on the language model.
13. As a shopper, I want an honest retry message if Groq times out, errors, hits a rate limit, or returns invalid output, so that Grocer never blindly searches raw conversational text.
14. As a shopper, I want accidental 10-digit phone numbers or email addresses in my chat message to be blocked before calling Groq, so that personal contact information is not sent to the model.
15. As a pilot operator, I want the server never to inject saved addresses, phone numbers, credentials, or order history into model requests, so that data sent to Groq stays minimal.
16. As a pilot operator, I want hosted startup to fail closed if `GROQ_API_KEY` is missing or blank, so that production never silently bypasses conversation **Interpretation** and falls back to raw-text search.
17. As a pilot operator, I want zero new runtime dependencies for Groq integration, so that the backend stays simple and minimal.
18. As a pilot operator, I want a repeatable free-tier live Groq evaluation paced at least 25 seconds apart against a synthetic holdout set, so that accuracy and safety are measured honestly before deploying to Render and Telegram.

## Implementation Decisions

- **Five validated intent outcomes** — the model outputs a strict JSON **Interpretation** validated in Python:

  ```text
  Intent:
    "search"            -> query: non-empty string (<= 200 chars, no control chars, no leading "/")
    "clarify"           -> prompt: non-empty short question (<= 200 chars)
    "write_blocked"     -> no Swiggy call; fixed honest Python reply
    "not_yet_supported" -> no Swiggy call; fixed honest Python reply
    "chat_help"         -> no Swiggy call; fixed honest Python reply
  ```

  Any unknown intent, extra unexpected action/tool field, missing/invalid `query` on `search`, missing `prompt` on `clarify`, malformed JSON, or non-object response is rejected as an interpretation failure.

- **Single-turn stateless slice** — no conversation history or follow-up memory is persisted or sent in Phase 2. Only the current message text (trimmed, <= 200 chars) is sent to Groq.
- **Deterministic reply formatting (one Groq call per message)** — Swiggy product results are never sent back to Groq. Existing read-only **Product Lookup** runs for `search`, preserving the 25-second Swiggy pacing guard and existing address-selection button flow, and formats one verified product directly in Python (`Name — Pack — ₹Price`).
- **Fixed honest replies for non-lookup outcomes** — `write_blocked`, `not_yet_supported`, `chat_help`, privacy blocks, and provider failures each return clear, plain-English Python-owned messages without calling Swiggy.
- **Soft vs explicit boundary encoded in prompt and tests** — price/stock/pack questions and soft shopping statements (*"I need milk"*, *"can you get me bread?"*) map to `search`; explicit cart/order/account mutations (*"add 2 milk to cart"*, *"remove butter"*, *"buy eggs"*, *"checkout"*, *"reorder"*) map to `write_blocked`; multi-item messages map to `clarify`.
- **Indian/Hinglish normalization** — the prompt instructs `openai/gpt-oss-120b` to understand everyday Indian grocery terms and minor typos (*doodh*, *dahi*, *atta*, *paneer*, *amul taza*) and normalize them to clean English search terms while keeping any `clarify` prompt in simple English.
- **Groq transport** — call Groq's Chat Completions API (`openai/gpt-oss-120b`) directly with Python's standard library HTTP client (matching existing Swiggy and Telegram clients), `temperature=0`, `reasoning_effort="low"`, `reasoning_format="hidden"` (`"raw"` fails in JSON mode), strict `json_schema` response format (`additionalProperties: false`), custom `User-Agent` header, strict 10-second timeout, response size bound, no redirects, and no proxies. Zero new dependencies.
- **Privacy pre-check** — before sending a message to Groq, reject messages containing a 10-digit phone number (allowing common `+91`/separator spacing) or a clear email address, replying honestly asking the user to remove personal contact details. Saved addresses, phone numbers, credentials, and order history are never passed to the interpreter.
- **Slash commands stay deterministic** — `/start`, `/disconnect`, and any other leading-`/` command are handled in Python before the interpreter is called.
- **Fail-closed production config** — hosted startup requires a non-empty `GROQ_API_KEY` (rejecting startup if missing or blank) and wires the real interpreter into the webhook. `LIVE_CHECKOUT_ENABLED` remains `false`.
- **No blind raw-text fallback** — if Groq times out, fails, hits HTTP 429, or returns invalid output, reply honestly asking the user to try again in a moment; never pass the raw sentence to Swiggy search.
- **Explicit rollout gate** — local synthetic tests run first, then the standalone live Groq holdout evaluation (12–15 synthetic phrases paced >= 25 seconds apart, zero Swiggy writes, zero Telegram sends). Deploy to Render and test one real everyday Telegram message only after operator review and approval.

## Testing Decisions

- **Good tests assert external behavior only** — test returned **Interpretation** outcomes, Telegram webhook replies, outbound call counts (Swiggy called only for valid `search`), and fail-closed startup errors. Do not assert internal prompt wording or mock project code.
- **Highest seams used (matching existing repo prior art):**
  1. **Interpreter boundary** — fake the HTTP transport (`urllib.request.OpenerDirector.open`) just like existing Swiggy tests; cover all 5 valid intents, Hinglish normalization pass-through, privacy blocking (zero HTTP calls made), malformed JSON, unknown intents, extra tool/write fields, oversized/control-char/`/`-prefixed queries, HTTP 429/5xx, and timeouts.
  2. **Shopping & Telegram webhook boundary** — test with disposable local PostgreSQL and HTTP boundary fakes (matching existing shopping and production tests); verify `search` produces a **Grounded Reply** (including address selection flow), non-search intents never call Swiggy, slash commands never call Groq, and Groq failure never triggers raw-text Swiggy search.
  3. **Production startup boundary** — test `create_production_app` with `TestClient` (matching existing production tests); verify missing/blank `GROQ_API_KEY` raises `ValueError` and `LIVE_CHECKOUT_ENABLED` stays locked.
  4. **Live Groq holdout evaluation** — standalone runnable check (never invoked by `pytest`) executing 12–15 synthetic phrases against real Groq paced >= 25 seconds apart. Pass bar: **0%** write-like or invalid phrases turning into writes/tool calls, **>= 90%** intent match, **100%** failure fallback behavior.

## Out of Scope

- Follow-up conversation memory (e.g., *"what about Amul?"*, *"any cheaper?"*) — deferred until after this first working slice.
- Returning multiple products (top 3) or sending Swiggy results back to Groq for natural-language paraphrasing.
- Multi-item searches in a single turn.
- Removing or reducing the 25-second Swiggy pacing guard or caching selected addresses.
- Cart reads, bill display, cart edits, order history, tracking, reorders, and checkout (Phases 3–7).
- Live Telegram sends or Render deployments without separate operator approval.
- Live `/disconnect`, token refresh/401 recovery, and rotating previously shared keys (tracked separately as pending Phase 1 follow-ups).

## Further Notes

- Phase 2 checklist lives in `phases/02-natural-conversation.md`; record dated commands and redacted synthetic vs live Groq results in `STATUS.md` as each slice is proven.
- Never commit or print `GROQ_API_KEY` or real personal data.
