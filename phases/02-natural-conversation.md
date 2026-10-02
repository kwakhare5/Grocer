# Phase 2: Natural conversation

**Done (2026-12-23):** Local synthetic suite (`160 passed`), Ruff, live paced Groq holdout eval (`14/14`, `write_leaks=0`), and Render deploy (`6bdfbe4`) confirmed in `@Grocerr_bot` are recorded in `STATUS.md`.

## Ordered checklist

- [x] **Scope and evaluation:** Supported read-only requests and holdout eval agreed; questions about quantity map to `search` while write-like requests stay blocked (`scripts/eval_groq.py`).
- [x] **Interpret one request:** Groq adapter (`app/conversation.py`) returns strict validated `Interpretation` JSON; provider failures return `provider_error`.
- [x] **Validate and ground:** Python validates intents, rejects tool/extra fields, blocks personal phone/email contacts before calling Groq, and grounds replies in Swiggy data.
- [x] **Respond through the journey:** Connected to search with distinct replies for supported, unsupported, blocked, and failed requests.
- [x] **Online slice:** Deployed `6bdfbe4` to Render (`dep-dclr0uks728c73fv51ug`), passed live Groq eval `14/14 (100.0%)`, and confirmed live in `@Grocerr_bot`.

## Open for grilling

Decide intent coverage, context, examples, thresholds, privacy, fallback and evaluation budget. Use Groq only; never send phone numbers, addresses, credentials or order history to the model. Authorized live evaluations are free-tier only and at least 25 seconds apart.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
