# Grocer

Grocer brings Swiggy Instamart to WhatsApp in everyday English. The approved backend rebuild is designed for any Instamart shopper.

- [Product requirements](PRD.md) define shopper behavior.
- [Technical specification](SPEC.md) defines the architecture and safety rules.
- [Build tickets](BUILD-TICKETS.md) define dependencies and acceptance.
- [Status](STATUS.md) records actual verification and current preview limits.

Use `grocer-cleanup-ai-proof` as the integration branch. The complete application rebuild is specified in [SPEC.md](SPEC.md#complete-rebuild--approved-december-17-2026); temporary worktree branches merge into the integration branch, not `main`. The hosting notes describe the existing preview. Live-provider qualification and hosted operations need separate approval.

## Local shopper journeys

Try “Find milk and eggs”, “Use home today”, “Show my cart” or “Add a new address”. The address flow asks for missing fields one at a time. Unfamiliar wording may need clarification. A search for an unfamiliar brand can ask for a tap before sharing the product name with Swiggy. Checkout remains locked.

With the disposable test database configured, run `python -m pytest -q -p no:cacheprovider tests/test_prose.py` for signed webhook journeys with scripted external responses.
Use the [verification skill](.agents/skills/verify-grocer/SKILL.md) to create or maintain cases and run the separately authorized read-only holdout. [STATUS.md](STATUS.md) keeps those results separate from signed local tests and live WhatsApp proof.

## Local WhatsApp handoff

The landing page creates a short-lived code and opens WhatsApp. The backend can validate a signed incoming request, save it, and process the number check separately. Set a dummy SWIGGY_CLIENT_ID to exercise local OAuth link preparation. The worker returns the prepared link for the test. With WhatsApp delivery configured, the job sends the link to the verified sender. The local tests exercise delivery and the callback with scripted provider responses.

- Python 3.12 dependencies are in requirements.txt and requirements-dev.txt.
- Use an empty local PostgreSQL database. Apply db/local-connect.sql to that disposable database only. The applied migrations under migrations/ are historical and are not part of this preview.
- Set DATABASE_URL, NEXT_PUBLIC_WHATSAPP_NUMBER, WHATSAPP_APP_SECRET, WHATSAPP_VERIFY_TOKEN, GROCER_CONNECT_SECRET, and GROCER_JOB_SECRET using local-only values.
- Serve the page at http://127.0.0.1:8000/ with python -m uvicorn grocer_backend.app:create_from_env --factory --host 127.0.0.1 --port 8000 --no-access-log. Access logging is disabled so the webhook verification token does not appear in the query log.
- The test suite uses GROCER_CONNECT_TEST_DSN pointed at a disposable database named grocer_connect_test on 127.0.0.1. Each test uses an isolated schema. Run pytest -q tests/ and ruff check . from the repo root.

The old application remains available in Git history.

## Swiggy callback

Keep the registered redirect URI at `https://grocerr.vercel.app/`. FastAPI handles OAuth query parameters at the root path. The live Vercel routes forward redesign sign-ins to the Render preview. See STATUS.md for the route and callback checks. Keep Uvicorn access logs off and verify that the hosting layers do not retain callback codes.

Enable sign-in with `SWIGGY_CLIENT_ID` and `GROCER_TOKEN_ENCRYPTION_KEY`, a dedicated Fernet key stored in the host's secret settings. Keep the key stable across restarts. The callback claims state before calling Swiggy and displays success only after saving the encrypted credentials.

The local schema is for disposable PostgreSQL. Review the Neon schema and app role before applying them. The single-tester preview and its verification are recorded in STATUS.md.

## Render preview deployment

[render.yaml](render.yaml) defines the preview blueprint for `main` with automatic deployment disabled. The existing hosted preview used the redesign branch. Confirm its source branch, the public routing, and rollback before an approved deployment. See [STATUS.md](STATUS.md) for recorded hosted evidence.

The preview service connects to the reviewed Neon preview schema. Use a restricted app role and set the connection string in the preview service's `DATABASE_URL`. Keep the existing database settings on the live Render service in place. The local schema file is for disposable tests.

Use a dedicated WhatsApp test sender with access confirmed in Meta. Set its Phone Number ID and access token as `WHATSAPP_PHONE_NUMBER_ID` and `WHATSAPP_ACCESS_TOKEN`. The backend checks the webhook's Phone Number ID against that setting. The preview only accepts events tagged with its configured test sender's Phone Number ID. The Render preview uses `GROCER_PREVIEW_AUTO_PROCESS=true` to wake the worker after responding to a webhook or completed callback. The authenticated job endpoint, `POST /internal/connect/process`, can recover pending work. A recurring QStash recovery schedule is configured on the preview. See [STATUS.md](STATUS.md) for delivery evidence and remaining pilot checks. An uncertain send is not retried automatically.

## Neon preview schema

Python connects to Neon PostgreSQL using `asyncpg`. Use the direct Neon endpoint for the small Render connection pool. The blueprint sets `GROCER_DATABASE_TLS_VERIFY=true` so Python verifies the server certificate and hostname. Configure the URL for asyncpg using the direct host, database, and restricted role. Omit the libpq-specific `channel_binding` URL parameter. The site still verifies ownership through WhatsApp and connects shopping accounts through Swiggy OAuth.

[db/neon-preview.sql](db/neon-preview.sql) is the initial schema proposal. Run it with `psql -f db/neon-preview.sql` after reviewing the target database and schema. It includes the same table definitions used by local tests and grants access only within the new `grocer_preview` schema. Create a separate restricted LOGIN role via SQL, grant it `grocer_preview_access`, and set its search path to `grocer_preview` in `neondb`. Set the password using `psql`'s interactive password prompt and save the resulting app connection in the preview service's `DATABASE_URL`. Existing schemas and the database owner's credentials are kept out of the app configuration.

## Vercel frontend preview

[vercel.json](vercel.json) serves `web/` and forwards Connect requests to the Render preview. The preview rewrite excludes the allowlisted production host. The Swiggy redirect remains `https://grocerr.vercel.app/`. The approved domain has routes for redesign sign-ins.

The landing serves its logo from `web/logo-mark.svg` and loads Google Sans with system font fallbacks.
