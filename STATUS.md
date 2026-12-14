# Grocer redesign status

Updated: 2026-12-12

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

## Live WhatsApp connection preview (2026-12-08)

- Pushed `codex/grocer-redesign` through `d735282`. GitHub still reports `main` at `cb74348`. The ten historical migrations were untouched.
- Applied the reviewed schema on Neon and verified the five tables and the TLS connection as the restricted app login. The owner credential is not used by Render.
- Render Free deployed the preview at https://grocer-redesign-preview.onrender.com. Live checks returned landing HTTP 200, JavaScript HTTP 200, a valid webhook verification challenge HTTP 200, signed empty webhook HTTP 200, and invalid phone HTTP 422.
- Meta returned HTTP 200 for the dedicated test number's webhook override, and a second read confirmed the override, the test account's app subscription, and the messages field subscription. The existing app-wide callback was unchanged.
- `python -m pytest -q -p no:cacheprovider tests/`: `16 passed in 3.23s`. Ruff: `All checks passed!`.
- Pending Karan's real phone test. Stop once the Swiggy link arrives. Its allowlisted redirect has not been wired to the preview callback. No live Swiggy exchange or order was performed.

## WhatsApp sender diagnosis and original branding (2026-12-08)

- The live connect link points to the sender ending in 5729. Meta lists it as `PENDING`. The old sender ending in 1707 could not be verified. Existing credentials received HTTP 403 when listing the business-wide inventory. No Meta route changed.
- Restored the original Grocer logo, white and blue palette, Fraunces and Golos Text. Verified the exact logo against main, HTTP 200 for its assets, and computed styles with no overflow in the local browser.
- The Vercel preview config passed instance validation against Vercel's published schema. No Vercel deployment or callback change was made.
- Local checks: `16 passed in 3.59s`, Ruff `All checks passed!`, and the Connect JavaScript syntax check passed.

## Existing Meta app moved to the redesign (2026-12-08)

- Meta app `1598054108618349` accepted the existing WhatsApp subscription update with HTTP 200. A follow-up GET returned `https://grocer-redesign-preview.onrender.com/api/whatsapp/webhook` and confirmed that the messages field stayed subscribed.
- The new endpoint echoed the verification challenge over HTTPS. The app-level route no longer points at the Render service that tracks `main`.
- No Meta app, WhatsApp Business Account, phone number, or Git branch was deleted. The GitHub `main` ref remains `cb74348`. The dedicated test number was last listed as pending, so live messaging is still unverified.

## Registered Meta sender and verified recipient (2026-12-08)

- Meta initially returned `133010 Account not registered`. Registering the existing test sender returned HTTP 200, and a follow-up read reported `CONNECTED`.
- Meta initially rejected the test message with `131030 Recipient phone number not in allowed list`. After Karan completed recipient verification, the same free test template returned HTTP 200 with a message ID. Delivery on the phone has not been confirmed.
- The dedicated sender's webhook still points to the redesign preview. The Render landing returned HTTP 200. The real inbound connect message and Grocer's resulting reply remain to be confirmed.

## First real inbound WhatsApp connect (2026-12-08)

- A read-only query on the live Neon preview found one inbound connect event for the pilot tester. Its outcome was `verified`; the sender challenge was verified and a Swiggy OAuth request was prepared.
- The Swiggy callback was not claimed and no Swiggy connection had been saved. The callback routing and end-to-end sign-in still need verification.

## Swiggy callback route live (2026-12-08)

- Published two project-level rewrites in Vercel Grocer. On `grocerr.vercel.app`, the root routes only redesign-format 43-character OAuth states to the Render preview. The exact callback-script path also routes to the preview to clear callback parameters from the browser URL.
- Live probes returned HTTP 200 for the ordinary landing and legacy 22-character state. The redesign callback and denied-callback probes reached FastAPI and returned the expected HTTP 400 for unknown states. The callback response was no-store and no-referrer, and the script returned HTTP 200.
- The Vercel production deployment ID and Git main commit were unchanged. No real Swiggy code was exchanged by these probes. Karan can now run a fresh WhatsApp connect and complete the sign-in on his phone.

## Shopping slice website handoff (2026-12-11)

- Local FastAPI HTTP smoke check: `Landing 200; both Connect links target the form; WhatsApp instructions present.` CSS, JS, the logo and both brand fonts each returned `200`.
- `python -m ruff check --no-cache .`: `All checks passed!`. `node --check web/connect.js`: exit 0. Scoped `git diff --check`: exit 0.
- The full pytest suite was not run. No disposable PostgreSQL test DSN was configured, and the Docker engine was unavailable. No live messages, provider calls, or deployment were made.

## Local shopping storage (2026-12-11)

- Applied `db/local-shopping.sql` after the Connect schema in the test’s isolated schema on disposable PostgreSQL 16. The new test first failed with `UndefinedTableError: relation "shopping_state" does not exist`.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short`: `17 passed in 2.38s`. `python -m ruff check --no-cache .`: `All checks passed!`.
- Verified separation by connected shopper, a temporary address switch leaving the default intact, duplicate WhatsApp event rejection, expiry limits, and removal of a shopper’s state when their connection row is deleted.
- Storage only. WhatsApp routing, app-level expiry cleanup, Swiggy calls, and hosted schema were outside this check.

## WhatsApp saved-address selection (2026-12-11)

- A signed synthetic WhatsApp conversation went through the webhook, local PostgreSQL, the authenticated worker, and scripted HTTP responses. It covered no address, one address, asking once when several are saved, reuse of the default, a one-time switch, a duplicate event, expiry cleanup, and refresh after a scripted Swiggy HTTP 401. HTTP 429 produced a plain reply and preserved the saved default.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short`: `18 passed in 2.65s`. `python -m ruff check --no-cache .`: `All checks passed!`.
- Address commands run only with the injected transport in the local app tests. Live verification, hosted schema, and product search are pending.

## Product search and recheck after an address change (2026-12-11)

- The signed local WhatsApp journey uses `find milk`, `more options` and `keep` or `keep 2`. A pending search resumes after address selection. The worker shows a confirmed pack and price, labels alternatives, and distinguishes no matches from a provider failure.
- Switching address clears the previous search options and rechecks the exact packs the shopper kept. The scripted conversation showed a price change from ₹60 to ₹65, an unavailable pack, and availability returning when switching back. An HTTP 429 during recheck preserved the list and reported that the new stock and prices could not be checked.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short` on disposable PostgreSQL 16: `19 passed in 3.04s`. `python -m ruff check --no-cache .`: `All checks passed!`. `git diff --check`: exit 0.
- The first shopping slice is verified with scripted provider responses. The hosted preview, live Swiggy search, and Groq interpretation of free text were outside this verification. Product search and `keep` make no Swiggy cart changes.

## Live shopping preview preparation (2026-12-11)

- Prepared an off-by-default native shopping worker for one configured tester on the dedicated preview sender. The worker checks new events and recovered rows against the same tester. Startup rejects an enabled preview when the required shopping tables are missing from its schema.
- The exact preview bootstrap and incremental SQL ran on disposable PostgreSQL 16. The preview role wrote the two shopping tables, generated identity ID `1`, and could neither create schema objects nor read an unrelated public table. Replaying the migration failed with `relation "shopping_state" already exists`; the prior test row count remained `1`.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short`: `20 passed in 3.29s`. Ruff: `All checks passed!`. `git diff --check`: exit 0. Two independent reviews covered the worker gate and migration.
- The changes are ready for review. No hosted schema change, push, deployment, or live shopping call was made.

## Shopper confirmed live Swiggy sign-in (2026-12-11)

- Karan reported that sign-in finished and Swiggy showed as connected after starting from the hosted Grocer preview. This is shopper-reported proof. No live database or provider records were inspected for this update.
- Saved-address and product-search verification still awaits the approved read-only preview rollout. The Vercel self-service landing is specified and awaiting approval to build.

## Self-service Vercel landing (2026-12-11)

- The existing website now uses a static phone hero. The main Connect action goes straight to the form; sign-in instructions follow. The original logo and fonts are intact.
- Local Edge rendered desktop at 1365px and mobile at 360px. Both checks printed: `phone visual and fonts loaded; no horizontal overflow; keyboard and retry passed.` The retry check simulated a failed Connect request at the browser boundary. `node --check web/connect.js` and `git diff --check` exited 0.
- `Existing Render preview: HTTP 200; Connect form present.` `Current Vercel landing: HTTP 200.` The new layout is local and ready for Vercel preview approval. No Swiggy MCP call was needed for the landing change and live sign-in from the new Vercel URL is pending.

## Backend rate-limit and reconnect safeguards (2026-12-11)

- The preview worker leaves at least 25 seconds between shopping actions and stops Swiggy requests after an HTTP 429 for its Retry-After window. It does not sleep or automatically retry the rejected request. The pause lives in the single worker instance. If Render restarts during a live rate limit, the operator must still wait out the original interval.
- The callback and shopping worker take the same per-shopper PostgreSQL lock before updating connection state, avoiding the earlier reverse order of connection and OAuth row locks.
- The targeted check first failed when two provider calls went out after a scripted HTTP 429. After the change it observed one call and both replies advised a two-minute wait. Full suite: `20 passed in 3.38s`. Ruff: `All checks passed!`. `git diff --check`: exit 0.
- Changes are local. No live Swiggy MCP request, hosted database change, or Render deployment was part of this check.

## Protected Vercel landing preview (2026-12-11)

- An independent agent deployed the static landing to [Vercel preview](https://grocer-4di36zgv5-kwakhare5s-projects.vercel.app/). The authenticated preview returned HTTP 200 for the updated landing, CSS, JavaScript, logo and both fonts. Anonymous access returned HTTP 302 to Vercel Authentication.
- The current public Vercel root, privacy, proof, and callback script still returned HTTP 200. Public routes and deployment protection were not changed. The prior live route version is `7f43901a-93c6-4eae-bfdf-bfe419d4ad74`.
- Use the existing Render redesign service as the landing origin for the current Vercel site after the branch push. This avoids changing preview protection. The backend branch was not pushed and Render was not redeployed.

## Render landing rollout (2026-12-11)

- Pushed `codex/grocer-redesign` to `0de264c`. GitHub `main` remained `cb74348`.
- Render preview deployment `dep-dcdpe756e07s739uerr0` reached `live` on the exact pushed commit. Public HTML and all five static assets matched the committed bytes. The Connect endpoint returned HTTP 405 for GET as expected.
- The shopping flag was verified off before deploy. This rollout did not change the hosted schema or call Swiggy.

## Public Vercel landing rollout (2026-12-11)

- [Grocer Connect](https://grocerr.vercel.app/#connect) serves the pushed landing from the existing Render preview. Vercel live route version `364da4a6-59b0-4e9c-b0f5-fd15a20c2eb2` adds seven exact host-scoped rules after the original OAuth routes. The existing production deployment was not replaced.
- Public probes returned `200` for the landing, all five static assets, `/privacy`, `/proof` and the callback script. Landing and asset bytes matched commit `0de264c`. Connect GET returned `405`. A malformed redesign-state callback returned `400` with `no-store`; legacy-state, code-only and error-only requests stayed on the previous site.
- The first route publish was rolled back after a check script failed. The second version passed both the deployment agent's checks and an independent verification. No synthetic Connect POST, WhatsApp send, or real Swiggy MCP call was made. Shopping stays off while the hosted migration awaits approval.

## Real read-only shopping enabled on the preview (2026-12-11)

- Applied the reviewed incremental shopping migration to the existing Neon `grocer_preview` schema over certificate- and hostname-verified TLS. The restricted Render login can use the two new tables and identity sequence and cannot create schema objects.
- Render preview deployment `dep-dcdpjadbedkc73a1ajrg` is live on `0de264c`. Shopping is enabled for one connected tester whose existing account identity was verified. The tester number and credentials were not logged. Live checkout is locked.
- The Render and public Vercel landings each returned `HTTP 200, landing and Connect present`. At initial verification, the live inbox had zero processed shopping events. The tester has been asked to send one real `find milk` message. Product and price proof is pending that message and reply.

## Live MCP response compatibility and rate-limit pacing (2026-12-11)

- The public [Swiggy rate-limit docs](https://mcp.swiggy.com/builders/docs/operate/rate-limits/) do not publish numeric caps or quota headers. The worker now starts normal actions without a fixed interval and pauses after HTTP 429 according to Retry-After. It uses the documented production guide's 30-second fallback if there is no usable header.
- A real read-only Swiggy call returned HTTP 200 but failed on a missing `result.structuredContent.success`. The worker now handles direct typed tool data as well as the wrapped form. Explicit tool and domain errors still fail.
- The background rerun returned `HTTP 200` for both `get_addresses` and `search_products`, with no quota headers. Example parsed at test time: Chitale Dairy Full Cream Milk, 500 ml, ₹40. No saved address details were logged, and no cart or order tool was called. This proves the real Swiggy result path separately from WhatsApp delivery.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short`: `20 passed in 3.48s`. Checkout remains locked. Ruff: `All checks passed!`. Scoped whitespace check passed. Pushed on `codex/grocer-redesign` as `2cf4111`.
- Render preview deployment `dep-dcdpmmd6e07s739v9oc0` reached `live` at `2cf4111`. Both public landings returned HTTP 200 and the single connected shopper remained enabled. There were no processed WhatsApp shopping events at verification time. GitHub `main` remained at `cb74348`.

## Grocer green landing (2026-12-11)

- [DESIGN.md](DESIGN.md) adapts the supplied reference to Grocer’s light landing. It uses a green accent, system sans type, and a working Connect form beside the static phone. The form appears first on mobile.
- Local Edge checks passed at 1365px and 360px for layout, keyboard access and retry. No webfont requests were made. Green button text contrast is `5.27:1`. `node --check web/connect.js` and scoped whitespace checks passed.
- Layout changes are local and have not been published. Connect backend behavior is unchanged.

## Green release, landing import and conversational search (2026-12-11)

- Render deployment `dep-dcdpt7i9lscs73fou5dg` went live at `4ad32ee`. The green landing and assets matched Git on both Render and Vercel. Privacy, Proof and the callback script returned HTTP 200. Karan reported that a real WhatsApp `find milk` message received a reply.
- Imported three uncommitted `web/` files from `feat/landing-21st` into the redesign branch in `61a2863`. Marked checkout, history and deletion features as planned where they had been described as available. No files outside `web/` were imported. Edge verification at 360px and 1365px passed for layout, Connect open/close, validation and retry.
- `74e8326` wires Groq structured shopping intent into the one-tester WhatsApp preview and removes the hard-coded grocery list. Python still owns authorization, shipping-address choice and all Swiggy calls. The Groq flag defaults off. The signed webhook test covered `milk`, `I want milk`, a natural-language egg search, rejected model write intent, and blocking an OTP from Groq.
- `20 passed in 4.40s`. Ruff: `All checks passed!`. JavaScript syntax and whitespace checks passed. The two new commits are local. The imported landing and Groq are not deployed. No live Groq request or billing check was made.

## Imported landing and conversational shopping live (2026-12-11)

- Pushed both commits to `codex/grocer-redesign`. Render deployment `dep-dcdt98jncjis73dnktjg` reached `live` at `74e8326`. Groq and read-only shopping were enabled for the one existing WhatsApp tester. Checkout remained locked.
- Both Render and public Vercel returned the imported landing and its three core assets with exact committed bytes. Public Privacy, Proof, callback and Connect route checks passed.
- The real Groq model classified “I want milk” as a milk search. The background check used that query with the connected account. Live Swiggy `get_addresses` and `search_products` both returned `HTTP 200`. The verified result at test time was Amul Taaza Milky Milk, 500 ml × 4, ₹116.
- The background provider check did not send a WhatsApp message or change the Swiggy cart. Free-text delivery through a real incoming WhatsApp message remains a separate verification. Karan previously reported a real reply to `find milk`.

## Cart and address local development (2026-12-11)

- Local cart and bill handling, address add/delete conversations, and a separate cart recovery claim schema have been developed. Cart and address provider writes default off. They are not deployed or live verified. The address write recovery path remains incomplete: a crash after an accepted create can permit a later duplicate.
- Disposable PostgreSQL 16: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` -> `38 passed in 8.46s`; `python -m ruff check --no-cache .` -> `All checks passed!`; `git diff --check` -> exit 0 with CRLF notices. Separate concurrent suite runs can interfere via shared PostgreSQL advisory locks; rerun serially.
- Karan approved the new cart claim schema for local and hosted preview and authorized live cart testing. The hosted migration was not applied. A durable independent scheduled digest scrub, verified rollout, and explicit push/deploy authorization remain before live cart writes. Checkout remains locked. No live provider calls or orders were made in this work.

## Redesign cleanup (2026-12-11)

- Removed unused font assets and their licenses, the unserved legacy logo, and generated local files. Updated the README to describe the existing preview. Kept applied migrations, tests, history and deployment workspace.
- Disposable PostgreSQL 16: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` returned `38 passed in 9.26s`. Ruff reported `All checks passed!`; `git diff --check` exited 0.
- Hosted rollout still requires the approved Neon owner connection and a verified scheduled cleanup. The remaining release waves are proposed in BUILD-TICKETS.md.

## First parallel release wave (2026-12-11)

- Integrated support and shopper-controlled report drafts, read-only order history, and a signed QStash wake-up endpoint behind its own configuration. PostgreSQL remains responsible for job claims. Hosting has no QStash signing keys configured.
- Authorized tester's direct Swiggy `get_cart` returned HTTP 200. Native numeric store IDs initially failed validation. After the parser fix the cart validated. The provider supplied a payable amount, but its listed charges did not sum to it, so the reply labels the discrepancy and withholds a complete bill.
- Disposable PostgreSQL 16: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` returned `49 passed in 8.36s`. Ruff reported `All checks passed!`. `git diff --check` exited 0 with line-ending notices.
- Preview Neon TLS and schema checks passed through the Render app role. That role cannot create tables and the claim table is absent. The saved Neon CLI access token returned HTTP 401. Cart and address writes stay disabled, and the cart migration and hosted scheduler remain pending.

## Hosted read-only preview (2026-12-11)

- Render deploy `dep-dce269qfngtc739t01a0` reports `live` at `8dc26bb`. Terminal HTTP checks returned 200 for the Render landing, CSS, logo and public Vercel landing. The unauthenticated worker returned 403. QStash wake returned 404 as expected with no scheduler configuration.
- The Swiggy cart test was a direct read using the approved tester's connected account. A real incoming WhatsApp cart or order-history reply remains unverified. No Swiggy cart write, address write, payment or order was performed.
- GitHub `main` remains `cb74348`. The Neon schema still needs owner access, and the independent scheduled digest scrub has not run in the hosted environment.

## Local reorder and checkout preparation (2026-12-11)

- Added exact-pack reorder preview and merge planning. It rechecks the accepted preview before producing quantities, preserves unrelated cart items and lists skipped items. WhatsApp acceptance and cart execution still need integration.
- Added the checkout approval validator for complete bills, shopper-bound WhatsApp taps, fresh account/cart/address/payment details, ten-minute expiry and the ₹1,000 cap. Durable checkout claims, UPI reconciliation and shopper routing still need integration.
- Disposable PostgreSQL 16: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` returned `54 passed in 8.29s`. Ruff reported `All checks passed!` and `git diff --check` exited 0 with line-ending notices.

## Hosted cart recovery and bounded live write (2026-12-11)

- The Neon owner migration matched the existing Render preview connection over verified TLS. Applied the cart and address claim migrations to `grocer_preview`. Verified the restricted app role has SELECT, INSERT, UPDATE and DELETE on the new tables and lacks TRUNCATE and schema CREATE.
- Configured both signing keys on the Render preview using project-local Upstash OAuth. The unsigned recovery endpoint returned HTTP 403. QStash Free US schedule `scd_5BvxhRq1KSDnTqCrnjPxfajWRReK` runs every five minutes. QStash logs show both the one-time and scheduled calls `DELIVERED` with HTTP 204.
- The approved tester's live cart check used the same durable claim, shopper lock, read-before-write and readback path as the worker. Swiggy confirmed a bounded quantity edit and confirmed the original basket and delivery address restored. This was direct worker verification, not real incoming WhatsApp. No checkout, payment, order or address write ran.
- Address recovery plus the local reorder and checkout preparation passed 58 tests in 10.97s on disposable PostgreSQL. Ruff and diff check passed. Address and cart writes remain disabled in the hosted app.

- Address recovery deployed successfully at `0242e03` on Render. Landing HTTP 200, unsigned recovery HTTP 403, and a fresh signed QStash wake was delivered with HTTP 204 after the deploy.
- Grocer redesign's project-only Upstash MCP and QStash skill are installed locally. OAuth succeeded and `redis_list_databases` passed. The global Codex configuration has no Upstash server entry.

## Real WhatsApp cart reply (2026-12-11)

- The approved tester's real incoming `cart` event was accepted and processed. Meta accepted the outbound cart reply about two seconds later. It included the complete bill, with no discrepancy warning. A separate live Swiggy read also returned HTTP 200 and its fee lines summed to the provider payable amount on this cart.
- Prior mismatching provider bills remain ineligible for checkout. The preview can open a tester-only edit window with an explicit deadline, configured signed recovery and the existing preview account.

- Render deploy `dep-dce2kn5g1s2s73bepk9g` is live at `c78b47a`. The previously authorized cart and throwaway address checks use a tester-only edit window ending at 22:42:43 IST on 2026-12-11. A local guard check confirmed expiry, named tester restriction and required scheduler configuration. Local suite: 58 passed in 10.91s, Ruff and diff check passed.

## Natural language audit and plan (2026-12-11)

The approved customer experience supersedes the preview's required commands, copied cart codes and address format. BUILD-TICKETS.md records the removal inventory and implementation waves. This audit changed documentation only. The existing preview evidence above still describes the behavior tested at the time.

## Remaining release work cross-check (2026-12-11)

The remaining release checklist in BUILD-TICKETS.md covers existing preview gaps, checkout and dependent features, and first-order and pilot acceptance. This was a documentation-only audit. No new behavior was implemented or verified.

## Natural-language implementation baseline (2026-12-12)

- Started a local, unwired typed conversation plan that distinguishes independent actions from dependent groups and rejects unexpected authority or provider-ID fields. It does not yet interpret messages, bind provider entities, or execute any action.
- Disposable PostgreSQL 16 on 127.0.0.1:55439: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` returned `60 passed in 10.56s` before the later contract tests. `python -m ruff check --no-cache .` returned `All checks passed!` at that point. Later contract-only tests: `4 passed in 0.03s` and scoped Ruff passed.
- Read-only inventory found that the current multipack parser cannot support safe unit-price tips, reconnect and delayed messages need stronger context binding, and address inputs need a private path before any model request. Keep checkout and hosted writes locked. The approved shopper flows, qualification, and release checklist remain open.

- Follow-up local foundation work adds an unwired private-address draft, unique shown-product binding, and a conservative unit-price comparison helper. Independent review found and prompted fixes for address conflicts and incomplete pack evidence. The helpers are not yet connected to the WhatsApp worker; they do not establish shopper-facing acceptance.
- Latest full local run on disposable PostgreSQL: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` returned `117 passed in 9.96s`. Full Ruff had passed before the latest address and tips edits; a final rerun is still required.
- Tip helper review remains open: after two attempted fixes, a provider name such as `Plain Oats 500-g` or `Eggs Pack of 6` can still conflict with its structured pack size; extremely small quantities also need handling. Do not wire or ship this helper. Project rules require stopping the repeated fix and explaining it.
- Final local checks after the foundation changes: disposable PostgreSQL 16, `python -m pytest -q -p no:cacheprovider tests/ --tb=short` -> `124 passed in 8.97s`; `python -m ruff check --no-cache .` -> `All checks passed!`; `git diff --check` -> exit 0 with CRLF warnings. No live API, hosted database, deploy or checkout was used.

## Tip comparison follow-up (2026-12-12)
- Reproduced conflicting names including `500-g`, a non-breaking hyphen, `Pack of 6`, and an implausibly tiny structured quantity. The comparison now suppresses a tip if the normalized brand or name has any numeric character or the normalized quantity is under one base unit. This deliberately omits some valid comparisons. The helper remains unwired and has not passed independent review or live-price qualification.
- `python -m pytest -q -p no:cacheprovider tests/ --tb=short` against disposable PostgreSQL: `130 passed in 20.48s`; `python -m ruff check --no-cache .` -> `All checks passed!`; `git diff --check` exited 0 with CRLF warnings.
- Authorized read-only live check: `get_addresses HTTP 200`; no address was selected because there was no unique saved/default address. A second `get_addresses HTTP 200` also stopped before search because no verified default was available. A later attempt to use the first returned address for the read-only search stopped with `ConnectError` before a provider response. No live search result or tip was validated and no cart, address, payment, or order was changed. Follow-up helper is `.scratch/verify-live-tip.py`; do not print addresses or credentials.

## Live tip comparison and interpreter progress (2026-12-12)
- Authorized read-only live test on a returned saved address: `get_addresses HTTP 200`; milk `search_products HTTP 200`, 41 primary packs, 0 tips; rice `search_products HTTP 200`, 29 primary packs, 1 tip. Example: India Gate Dubar Basmati Rice 5 kg at ₹815 versus 1 kg at ₹167; ₹163/kg is lower than ₹167/kg. Prices are point-in-time evidence. No cart, address, payment or order write. The earlier connection error did not recur; its cause was not established.
- Added an unwired Groq conversation interpreter and synthetic boundary tests. It is not a complete privacy gate and must not be connected until private messages are routed locally, references grounded and safe replies provided. Ordinary-language shopper routing and release work remain incomplete.
- Disposable PostgreSQL: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` -> `158 passed in 9.84s`; `python -m ruff check --no-cache .` -> `All checks passed!`. No deployment or hosted schema change.

## Natural-language privacy groundwork (2026-12-12)
- The signed webhook now admits bounded private follow-ups into the encrypted connected-shopper inbox before worker routing. A signed webhook test confirms a phone reply during address collection is processed locally without a Groq call or provider write. The current worker still replies with the legacy address format; ordinary-address collection is not wired.
- Scheduled Connect processing now expires shopping inbox messages and encrypted sessions even when the shopping worker is disabled. A local internal-job test exercises the disabled-worker case.
- The private address draft rejects several mixed or secret examples, but independent review found more unhandled variants after two fixes, including `please cancel my order` and `security code 837` embedded in an address. Stop under project rules; do not wire this draft or claim a complete privacy gate. The legacy Groq path also still requires a reliable gate for arbitrary text. No natural-language end-to-end shopper journey is complete.
- Disposable PostgreSQL 16: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` -> `166 passed in 10.40s`; `python -m ruff check --no-cache .` -> `All checks passed!`; `git diff --check` -> exit 0 with CRLF warnings. No live API, hosted database, schema change or deployment.

## Local conversational shopper and privacy gate (2026-12-12)

This supersedes the privacy groundwork stop above. Address collection now accepts structured location fragments locally and asks for missing fields one at a time. The earlier mixed-message examples are covered by signed webhook tests. The worker and the active Groq adapter both require a limited public vocabulary. Unfamiliar text can require clarification. A short unfamiliar product query can go directly to Swiggy after a bound search tap. This is a limited English routing policy, not proof that arbitrary prose is safe.

Signed webhook journeys exercise queued and duplicate private replies, address confirmation and cancellation, reconnection, independent reads, named cart edits, conditional availability, price and cart changes, clear confirmation, untrusted model responses, history, delivery status without ETA and locked payment. A 500 ml × 4 offer cannot satisfy a 500 ml condition. The comparison uses current search evidence only. The live milk and rice results above were separate read-only checks.

Final local checks on disposable PostgreSQL 16, with scripted external responses

```text
python -m pytest -q -p no:cacheprovider tests/ --tb=short
........................................................................ [ 36%]
........................................................................ [ 73%]
....................................................                     [100%]
196 passed in 16.20s
python -m ruff check --no-cache .
All checks passed!
```

`node --check web/connect.js` exited 0 without output. `git diff --check` exited 0 with LF to CRLF warnings.

Open work includes broader English and multi-action coverage, legacy prompt removal, reorder, checkout integration, proactive tracking, preferences and privacy deletion. Hosted WhatsApp verification still requires deployment approval. No hosted changes, live writes, real orders or schema changes in this slice.

## 2026-12-12 — Paused at Karan’s request, partial local integration

Karan approved additive tables for the existing redesign Neon preview after local checks and review, then asked to pause immediately for usage limits. Prior approval covers redesign preview deployment and limited tester verification. Nothing hosted changed this session. Keep checkout locked. Karan places the first real order. No production, main, invitation or paid-service changes.

Resume only in C:/Users/kwakh/.codex/worktrees/grocer-redesign/Grocer on codex/grocer-redesign. Preserve all uncommitted files including project Upstash settings. Terminal only. See BUILD-TICKETS.md remaining release checklist. This note supersedes older handoffs. All changes local, no commit. Separate working snapshots under C:/Users/kwakh/.codex/worktrees/grocer-release-{history,privacy,pay}/Grocer have pending work. DO NOT merge whole snapshots. They started with copies of the integration changes. Compare only assigned files.
- History order_history.py, tracking.py and test_release_order_reads.py copied earlier. Check isolated history tree for later changes, support, milestone store/scheduler, SQL and tests. Still wire opt-out, confirmed order IDs and active deletion/purge.
- Privacy module and local SQL copied, compare latest and bring tests/test_privacy.py from privacy worktree. Signed settings deletion test passed. Verify active-order guard and scheduled cleanup with checkout and tracking together.
- Pay checkout_approval.py, checkout_flow.py, checkout_provider.py, db/local-checkout.sql and tests/test_checkout_flow.py copied mid-development. Compare latest pay worktree and integrate remaining changes/tests. Signed checkout simulation passes using MockTransport only. Finish scheduled reconciliation, receipts, payment unknown and partial outcomes. Do not enable real orders. Review approval invalidation and pending writes.
- Integrated named multi-edits with one claim, removed legacy cart/address code prompts and migrated recovery tests, added order reads, latest-order exact reorder with refreshed digest and skipped packs. Review mixed actions, ambiguous follow-ups, Go To Items, personalized suggestions, privacy and recovery before rollout. Review reorder preview equality and available provider fields. Local full suite, independent review, general lint, JS and diff checks, hosted migration/grants and deployment, WhatsApp acceptance and launch gates remain outstanding. No full release claim.

Local evidence on disposable PostgreSQL 16 with synthetic provider responses, at successive checkpoints

~~~text
python -m pytest -q tests/test_prose.py tests/test_cart_recovery.py tests/test_address_conversation.py --tb=short
........................                                                 [100%]
24 passed in 92.05s (0:01:32)
python -m pytest -q tests/test_prose.py -k 'reorder or history' --tb=short
..                                                                       [100%]
2 passed, 12 deselected in 1.89s
python -m pytest -q tests/test_checkout_chat.py tests/test_prose.py -k 'checkout or settings or history' --tb=short
...                                                                      [100%]
3 passed, 13 deselected in 2.61s
~~~

Restart disposable grocer-nl-baseline on loopback port 55439, use GROCER_CONNECT_TEST_DSN for grocer_connect_test, run suites serially. The prior 196-test baseline predates these changes.

# Resume note — 2026-12-13

Continue in this redesign worktree. All work is local and uncommitted. Neon preview tables and preview deployment are approved after local checks and review. No hosted action has occurred. Checkout remains locked, and Karan places the first order.

Integrated latest isolated support, history, tracking, privacy, checkout and milestone modules. Worker deletion checks current active orders and schedules further checks. An incomplete provider response retains data and blocks deletion. Cart and address claims revoke checkout approvals. Reorder and conversational work remain under review. Checkout and milestone modules still need scheduled reconciliation and notification wiring, confirmed order registration, end-to-end signed tests, and independent review. Verify cancellation, active deletion, reconnect and fail-closed behavior, then complete remaining BUILD-TICKETS.md checklist. Do not deploy or apply schema while these gates are unfinished. Compare remaining isolated pay changes before integration.

Full local suite after module integration, before approval-revocation change: 240 passed in 33.34s. After that change, focused signed journeys: 27 passed in 16.12s. Ruff passed and node --check web/connect.js exited 0. git diff --check reported a pre-existing handoff blank line, fixed in this update. Tests use disposable PostgreSQL and simulated providers. No live tests or hosted changes this session.

## 2026-12-13 — Local release integration and preview schema

Natural-language cart, reorder preview, personalized suggestions, Go To Items, history, privacy, support, checkout qualification and delivery recovery were integrated locally. Checkout remains locked. Payment and delivery recovery use durable claims and privacy deletion clears the recipient. Ambiguous payment results stay blocked. Last-order reorder requires exact provider pack IDs, which remain unverified in real history.

Disposable PostgreSQL and simulated providers, final integrated suite

```text
python -m pytest -q -p no:cacheprovider tests/ --tb=short
........................................................................ [ 27%]
........................................................................ [ 54%]
........................................................................ [ 81%]
.................................................                        [100%]
265 passed in 35.19s
python -m ruff check --no-cache .
All checks passed!
node --check web/connect.js
exit 0, no output
git diff --check
exit 0, LF-to-CRLF warnings
```

The additive release migration was tested on disposable PostgreSQL in a rolled-back transaction. With Karan’s approval, it was then applied to the existing Grocer Neon `grocer_preview` schema. The restricted preview login has SELECT, INSERT, UPDATE and DELETE on seven new tables, no TRUNCATE and no schema CREATE. Historical migrations were unchanged.

Authorized read-only Swiggy checks on the tester account returned `get_orders HTTP 200` with zero recent orders and `get_addresses HTTP 200`, `your_go_to_items HTTP 200` with 17 available packs. No provider write or personal details were printed. Empty history cannot establish whether real past-order entries carry both exact pack IDs. The tester’s first order, complete WhatsApp qualification, live write restoration, milestone delivery, monitoring and pilot gates remain open. A provider result with no reliable order ID remains blocked pending reliable evidence or Swiggy support. No claim of full launch readiness is made.

### Hosted preview verification — 2026-12-13

Preview branch commit `5278c3c` was pushed and Render deployment `dep-dcfdl0rl550s738q8o30` reached `live`. The existing tester-only shopping and Groq flags are enabled, the cart/address write deadline is expired, and live checkout remains locked. The Render root and public Vercel landing, privacy and proof pages returned HTTP 200. The Render service itself returned 404 for `/privacy` and `/proof`, which are served by the public Vercel site. Unsigned recovery and WhatsApp webhook POSTs returned HTTP 403.

A signed preview recovery probe initially returned HTTP 403. A second independently signed probe passed local validation and returned HTTP 204. The difference is not established, and this proves the handler accepts a signed wake, not that the external recurring schedule fired.

The tester’s WhatsApp milk message and address reply were recorded and processed. Meta accepted the address-selection question, and Karan confirmed that the subsequent milk result included a price. No cart, address, payment or order write was made in this verification. Read-only `get_orders` returned no recent orders, and `your_go_to_items` returned 17 available packs for a saved address.

### Cart-read checkpoint — 2026-12-13

Karan sent a natural-language cart request. The signed event was processed, Meta accepted the cart reply, and the delivered response contained a full bill without code-based edit instructions. A separate authorized read returned HTTP 200, an editable nonempty cart and a complete bill. A local fingerprint was recorded for comparison, but must be refreshed before any later test because the cart can change outside Grocer. No live cart or address write was made. Karan asked to pause before opening the tester-only write window.

### 2026-12-14 — Cart bill recheck

Read-only tester cart request returned HTTP 200. Its item/address fingerprint matched the December 13 baseline and Swiggy returned a safely replaceable nonempty cart. The current payable amount exceeds the displayed bill lines by 30 paise, so Grocer does not claim a complete bill. Two read-only Swiggy requests were sent less than the required 25 seconds apart. Future live checks must wait at least 25 seconds. No cart, address, payment or order writes were made, and the preview write window remains closed. Waiting for Karan to confirm whether the WhatsApp cart reply displays the mismatch warning. The recurring recovery schedule has not been reverified because the project-local Upstash MCP is not exposed in this session.

### 2026-12-14 — Cart wording fix

The tester sent “What’s in my cart?” using U+2019 and received a grocery search question. A signed local webhook test reproduced the exact symptom. The cart route now accepts the curly apostrophe. The test passed after the fix. Disposable PostgreSQL with synthetic provider responses: `python -m pytest -q -p no:cacheprovider tests/ --tb=short` → `266 passed in 67.43s (0:01:07)`. `python -m ruff check --no-cache .` → `All checks passed!`. The live cart's 30-paise mismatch remains subject to confirmation after deployment. No account or cart writes occurred.
