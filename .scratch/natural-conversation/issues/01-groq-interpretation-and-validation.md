# 01: Groq interpretation and validation boundary

**What to build:** Interpret a single customer message into one of the five validated **Interpretation** outcomes (`search`, `clarify`, `write_blocked`, `not_yet_supported`, `chat_help`) using Groq `openai/gpt-oss-120b` over standard-library HTTP with zero new dependencies. Reject messages containing obvious phone numbers or emails before any outbound call, understand common Indian/Hinglish terms and typos by normalizing to clean English search terms, and return a distinct failure outcome on timeouts, HTTP errors, rate limits, or invalid model outputs.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Messages containing a 10-digit phone number (including common `+91`/spacing variants) or clear email address return a privacy-blocked outcome without making an outbound Groq request.
- [x] Valid JSON responses for `search`, `clarify`, `write_blocked`, `not_yet_supported`, and `chat_help` pass strict Python validation; `search` requires a trimmed non-empty query `<= 200` chars with no control characters or leading `/`, and `clarify` requires a trimmed non-empty short prompt `<= 200` chars.
- [x] Prompt instructs the model to treat price/stock/pack questions and soft statements (*"I need milk"*) as `search`, explicit cart/order/account edits as `write_blocked`, cart/bill/order/tracking reads as `not_yet_supported`, multi-item or vague requests as `clarify`, greetings/help as `chat_help`, and Indian/Hinglish terms (*doodh*, *dahi*, *atta*, *paneer*) as normalized English `search` queries.
- [x] Requests use Groq `openai/gpt-oss-120b` with `temperature=0`, JSON object response format, 10-second timeout, bounded response size, no redirects, no proxies, and never include saved addresses, phone numbers, credentials, or order history.
- [x] Unknown intents, unexpected extra action/tool fields, malformed JSON, empty/oversized bodies, HTTP 429/5xx, network errors, and timeouts return a distinct provider-failure outcome without raising raw secrets or leaking API keys.
- [x] Zero new runtime dependencies are added.
- [x] Targeted pytest suite (using HTTP boundary fakes) and Ruff pass.
