# Grocer redesign status

Updated: 2026-12-08

- Source of product requirements: PRD-REDESIGN.md.
- The old application, build and deployment entry points, legacy tests, and superseded implementation guides are retired from the redesign branch. Previous results remain in Git history.
- The 10 applied migrations remain unchanged. The local connect handoff is the first working slice.
- Reset verification: git diff --cached --check passed. Git lists no tracked app, backend, tests, scripts, or old CI workflow. No application tests ran after the reset.
- Karan approved the technical spec and build tickets on 2026-12-08. Ticket 1 is in progress. The local number check and authorization link preparation are implemented. Delivery, OAuth callback, and token exchange remain open.

## Local connect handoff verification (2026-12-08)

- pytest -q -p no:cacheprovider tests/ with disposable PostgreSQL 16: 9 passed in 1.78s.
- ruff check --no-cache .: All checks passed!
- node --check web/connect.js: exit 0.
- Local Edge browser check, with WhatsApp navigation intercepted: 360px and 1280px had no horizontal overflow; form validation and handoff passed.
- The tests use signed synthetic WhatsApp requests. No real messages, Swiggy OAuth, or provider writes ran.

## Local Swiggy sign-in link verification (2026-12-08)

- pytest -q -p no:cacheprovider tests/ with disposable PostgreSQL 16: 10 passed in 2.04s.
- ruff check --no-cache .: All checks passed!
- Verified the worker prepares a link only after a matching sender, with the approved exact redirect URI, a fresh state and PKCE challenge, and no phone number or verifier in the link.
- No real WhatsApp message, Swiggy sign-in, or token exchange ran.

## Local Swiggy callback verification (2026-12-08)

- `python -m pytest -q -p no:cacheprovider tests/` with disposable PostgreSQL 16: `13 passed in 2.64s`.
- `python -m ruff check --no-cache .`: `All checks passed!`.
- `node --check web/callback.js`: exit 0.
- A real local database and scripted provider responses proved a single exchange under concurrent callbacks, encrypted storage, rejection of expired and replaced state, and a fresh sign-in after an uncertain exchange.
- A local browser preview uses simulated WhatsApp and Swiggy. The browser can show that the connection saved. Outbound WhatsApp, live OAuth, hosted schema review, and deployment remain open.

## Render preview readiness (2026-12-08)

- Created `codex/grocer-render-whatsapp` in the redesign worktree. The existing Render service tracks `main`, and Meta app `1598054108618349` has an active WhatsApp callback to that service. Both read-only API checks returned HTTP 200.
- Render and local saved WhatsApp credentials could not read the configured phone or business account (HTTP 400, Meta code 100/subcode 33). The saved database configuration does not point at Neon.
- The separate Free Render blueprint's exact start command returned HTTP 200 for the landing page and the Meta webhook verification challenge against local PostgreSQL. `python -m pytest -q -p no:cacheprovider tests/`: `13 passed in 2.35s`. Ruff: `All checks passed!`.
- The preview is local. A usable test sender, a reviewed Neon schema and its connection, outbound WhatsApp replies, and preview routing for the allowlisted Swiggy redirect are pending. No provider settings or deployed services were changed.

## Outbound WhatsApp sign-in verification (2026-12-08)

- Restored the original `codex/grocer-redesign` branch and configured the separate Render preview blueprint to track it. Deleted the redundant local branch after verifying it had no unique commits.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short` against disposable PostgreSQL 16: `15 passed in 3.18s`. `python -m ruff check --no-cache .`: `All checks passed!`.
- Tests exercised a signed WhatsApp message through the connect job and confirmed that the verified sender's sign-in link was submitted once. The callback queued a confirmation after success. The worker did not repeat the send after a scripted Meta timeout.
- Live deployment is still waiting for the Neon schema and restricted connection, the preview worker schedule, the test sender credentials and routing, and Vercel preview callback routing. No live message was sent.

## Neon read-only connection and schema proposal (2026-12-08)

- Connected to the Grocer Neon database with asyncpg 0.31.0 over certificate- and hostname-verified TLS. A read-only transaction returned database `neondb`, no `grocer_preview` schema, and no tables in `public`.
- Applied `db/neon-preview.sql` to disposable local PostgreSQL 16. The restricted role saw five preview tables and inserted an outbound row. It could neither create objects in the preview schema nor insert into the existing public inbox table.
- `python -m pytest -q -p no:cacheprovider tests/`: `15 passed in 3.65s`. Ruff: `All checks passed!`.
- The hosted schema and restricted login have not been created. The Render preview is not deployed.
