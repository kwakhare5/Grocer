# AGENTS.md - Grocer

Global rules: read C:\Users\kwakh\.agents\AGENTS.md first. This file adds project-specific rules. It can make global limits stricter, never looser. Do not repeat global rules here.

## 1. What this is
- One-line promise: Grocer is Swiggy Instamart on WhatsApp — chat is the front door to shopping, stock/store questions, saved addresses, order history, tracking, reorders, payments, support, and privacy.
- What is out of scope: Features no Instamart MCP tool can carry out. Live automated checkout during the build (Karan tests and places first real order).

## 2. Stack and commands
- Approved stack, design, and ticket order live in SPEC.md and BUILD-TICKETS.md.
- The local backend serves health and a fail-closed callback, not working sign-in. Current setup and verified commands are in README.md; do not assume historical commands still work. Keep access logs free of request secrets.
- Build the smallest real working slice first. Follow one ticket at a time; do not add speculative abstractions, services, dependencies or later features. Keep safety checks intact and prove each slice.

## 3. Project rules
- Data contract: MCP endpoint is `https://mcp.swiggy.com/im`. Swiggy clients were registered with Vercel and Render callback URLs; verify the selected client's exact registered callback and hosted logging before enabling OAuth.
- Invariants and gotchas:
  - Use Neon for the pilot and a disposable local PostgreSQL database for tests. Tests never use the pilot database.
  - Groq is the only LLM: `openai/gpt-oss-120b` behind a provider adapter. No second provider.
  - Real-order capable, live order locked: `LIVE_CHECKOUT_ENABLED=false` by default.
  - ₹1,000 default budget cap.
  - Website number policy: The website renders no phone number. Never publish Karan's real number; agree the sender-discovery design before adding any link.
  - No fake claims: Feature is DONE only with proof command, date, and raw output in `STATUS.md`.
  - Full tool coverage is a later product goal: every documented Instamart MCP tool is reachable by chat or gets an honest "not supported" reply. Do not build it ahead of the active ticket.
  - Karan authorizes real Groq, Neon connectivity and read-only Swiggy MCP calls for this project. Use the free tier, synthetic inputs where possible, and pace live evaluations at least 25 seconds apart; stop if quota or cost is uncertain. Continue isolated synthetic tests and never call a simulated pass live proof.
  - Real account writes require separate authorization. Keep checkout locked, do not send Meta messages or alter hosted services without separate authorization, and follow the live qualification safeguards and free-tier limits in SPEC.md.
  - No paid hosting. Render and Neon stay on approved free tiers. Persist and recover only what the active ticket needs; do not introduce another service without approval.
  - Python Muscle vs LLM Brain: LLM handles conversation behind provider adapter; never calls Swiggy directly. Python enforces capabilities, safety classes, math, budget caps, cart SHA-256 fingerprints, and 3-lock checkout gate.
  - Physical button tap only (Lock 1): Order placed ONLY if user taps WhatsApp button. Text "yes" never orders.
  - Refresh first, then park: Stored refresh token used on expiry/401.
  - DPDP Compliance & 24h Data Minimization: Customer addresses and order snapshots deleted from DB storage after 24 hours.
  - Unknown never writes: Safety classes (`read`, `basket`, `account`, `money`). Read capability never reaches a write path.
  - Swiggy errors are not data: `success: false` raises `SwiggyToolError` with reason. Never validate as success model.
- Strict types: Use strict Pydantic models where needed. No `any` or loose casts in TypeScript if introduced later.
- Never commit secrets, passwords or API keys. Keep them in an untracked `.env` or environment variables.
- Historical SQL remains in Git; the legacy database was not migrated to Neon. Do not modify the pilot database, migration ledger or existing data without approval; never rewrite an already-applied migration.
- Security and privacy rules: 24h data minimization. Website opens Swiggy sign-in directly, then WhatsApp with a prefilled message; bind an account only after confirmation from the sender. Abandoned or failed reconnects leave existing connections unchanged. The website stores no phone number.

## 4. UI rules (only for projects with a UI)
- Follow the landing requirements in PRD.md and the existing shared styles in `web/connect.css`.
- No inline styles.
- Handle loading, empty and error states for every async call.

## 5. Surfaces and verification
- Target surfaces: WhatsApp webhook, website landing and privacy pages, and OAuth connect flow. The existing website is retained; its backend-dependent flows and all backend routes need to be rebuilt.
- Done check: run the applicable tests and Ruff once they exist, plus the relevant real-provider journey. Record commands, date and redacted raw results in `STATUS.md`; never present old test output as proof of the new build.

## 6. Project-specific stops
- The proposed end-to-end milestone order lives in BUILD-TICKETS.md. Current proof lives in STATUS.md. Await Karan's plan approval before building; prove real providers early and report real versus synthetic evidence separately.
- Stops this project adds on top of global limits: Never place a live order (`LIVE_CHECKOUT_ENABLED` stays false). Do not alter Karan's real Swiggy account data without separate authorization. Never exceed token rate limits (pace live evaluations at >=25s).

## 7. Folder map
- `web/`: Existing website retained for reuse.
- `app/` and `tests/`: local health service and isolated foundation tests. No current local migrations. Past SQL is retained in Git history, and existing database state must be preserved.

## 8. Open decisions
- Launch checklist and real order verification post-handoff (recorded in `STATUS.md`).

## 9. Do not touch
- Existing Neon data, migration ledger and applied migration history without specific approval.
- Historic tags `legacy-main-2026-10-28` and `legacy-codex-2026-10-28`.

## 10. Doc map
- `README.md` explains setup and links to the working docs.
- `PRD.md` defines product requirements.
- `SPEC.md` defines the architecture and safety rules.
- `BUILD-TICKETS.md` defines work order and acceptance.
- `STATUS.md` records current evidence and release gaps.
- `.scratch/HANDOFF.md` carries context between chats.
