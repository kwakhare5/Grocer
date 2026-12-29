# AGENTS.md - Grocer

Global rules: read C:\Users\kwakh\.agents\AGENTS.md first. This file adds project-specific rules. It can make global limits stricter, never looser. Do not repeat global rules here.

## 1. What this is
- One-line promise: Grocer is Swiggy Instamart on Telegram for the single-user pilot — chat is the front door to shopping, saved addresses, order history, tracking, reorders, support handoff, and privacy.
- Out of scope: Features no Instamart MCP tool supports. Live automated ordering during the build (Karan tests and places the first real order).

## 2. Stack and commands
- Approved stack, design, and milestone order live in `SPEC.md` and `BUILD-TICKETS.md`.
- Keep access logs free of request secrets (`--no-access-log`).
- Make the smallest change needed. Do not add speculative abstractions, services, or dependencies.

## 3. Project rules
- Copy style: Simple, YC-style copy everywhere (all pages, whole project): short, plain sentences and limited words so any visitor understands it in seconds. No unnecessary jargon, model names, internal flags, or dense technical terms unless essential.
- Canonical terms (`GLOSSARY.md`): Use `spending limit`, `cart check code`, `unconfirmed change`, `unconfirmed order`, `selected address`, `disconnect`, `turned off`, and `Could not...`.
- Data contract: MCP endpoint is `https://mcp.swiggy.com/im`. Hosted OAuth uses client `swiggy-mcp` (`https://grocerr.vercel.app/` redirecting `?state=` to Render `/oauth/callback`).
- Invariants and gotchas:
  - Use Neon for the pilot and a disposable local PostgreSQL database for tests. Tests never touch the pilot database.
  - Groq is the only LLM: `openai/gpt-oss-120b` behind `app/conversation.py`. No second provider.
  - Live ordering stays locked: `LIVE_CHECKOUT_ENABLED=false` by default.
  - ₹1,000 default spending limit.
  - Pilot identity: restrict the Telegram bot to Karan's Telegram user ID; never publish personal phone numbers.
  - No fake claims: A feature is DONE only with dated command and redacted raw output in `STATUS.md`.
  - Free tiers only: Render and Neon stay on approved free tiers. Pace live Groq evaluations at least 12 seconds apart; stop if quota or cost is uncertain. Never call a synthetic pass live proof.
  - LLM never calls Swiggy directly. Python enforces capabilities, totals, spending limits, SHA-256 cart check codes, and the 3-lock checkout gate.
  - Physical button tap only (Lock 1): Order placed only on a Telegram confirm button tap. Text `"yes"` never orders.
  - Refresh first, then park: Stored refresh token is used on expiry or 401; uncertain refreshes fail closed until reconnect.
  - Data minimization: Addresses and past orders stay in server memory only (up to 10 minutes, never stored in PostgreSQL). Numeric Telegram update IDs and finished checkout-lock rows are purged after 24 hours.
  - Unknown never writes.
  - Swiggy errors are not data: `success: false` raises `SwiggyToolError`. Never treat errors as empty success results.
- Validation and lint: Use dataclasses and strict runtime validation (checked with Ruff). Keep secrets in environment variables or untracked `.env`; never print or commit them.
- Database safety: Do not modify existing Neon data, `pending_credentials`, migration ledger, or applied migrations without separate approval.
- Reconnect safety: Bind an account only after Telegram confirm tap. Abandoned or failed reconnects leave existing connections unchanged.

## 4. UI rules
- No inline styles.
- Handle loading, empty, and error states for every async call.

## 5. Surfaces and verification
- Target surfaces: Telegram webhook, website landing/privacy/terms pages, and OAuth connect flow.
- Done check: run applicable `pytest` and `ruff`, plus the relevant real-provider check. Record dated commands and redacted outputs in `STATUS.md`.

## 6. Project-specific stops
- Never place a live order (`LIVE_CHECKOUT_ENABLED` stays `false`).
- Do not alter Karan's real Swiggy account data, send real Telegram messages, or alter hosted services without separate approval.
- Never exceed Groq free-tier rate limits (pace live evaluations at least 12s apart).

## 7. Folder map
- `app/`: FastAPI backend, Swiggy client, Groq adapter, Telegram webhook, and static site (`app/site/`).
- `tests/`: synthetic unit and integration tests.
- `phases/`: completed phase checklists (1–8).
- `docs/`: `data-inventory.md`, `runbook.md`, and `test-log.md`.

## 8. Open decisions
- Observe real Swiggy past-order and delivery-tracking reply shapes once a real order exists.
- Approve and place the first real order separately (`LIVE_CHECKOUT_ENABLED=false` until then).

## 9. Do not touch
- Existing Neon data, migration ledger, applied migration history, and `pending_credentials` without separate approval.
- Historic tags `legacy-main-2026-10-28` and `legacy-codex-2026-10-28`.

## 10. Doc map
- `SPEC.md`: architecture and safety rules.
- `BUILD-TICKETS.md`: milestone checklist.
- `GLOSSARY.md`: plain project terms.
- `STATUS.md`: dated proof and release gaps.
- `.scratch/HANDOFF.md`: current state between chats.
