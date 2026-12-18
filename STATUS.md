# Grocer status

## December 18, 2026

- Karan approved a connection-only milestone before shopping: direct website-to-Swiggy sign-in, existing free Render backend, and one connectivity reply to his WhatsApp number. See [BUILD-TICKETS.md](BUILD-TICKETS.md). This is not yet complete.
- Karan approved a thin end-to-end milestone sequence in [BUILD-TICKETS.md](BUILD-TICKETS.md): real-provider smoke tests first, then local search and early WhatsApp. Existing synthetic Connect/intake work below is retained for review and is not proof of live functionality.
- Groq smoke test, December 18, 2026: one synthetic prompt sent to `openai/gpt-oss-120b` using the local key after Karan confirmed its organization is on the Free tier:

  ```text
  HTTP: 200
  Elapsed seconds: 1.11
  Model: openai/gpt-oss-120b
  Response: 'OK'
  Usage: prompt_tokens=76, completion_tokens=47, total_tokens=123
  ```

  The request used `POST https://api.groq.com/openai/v1/chat/completions`; it proves a provider response, not a Grocer app journey.
- An initial unauthenticated MCP initialize request returned HTTP 401 with an authentication challenge; the later authenticated checks below succeeded. The configured app must not be exposed to real traffic.
- Swiggy sign-in discovery, December 18: the provider metadata advertises OAuth authorization-code flow with PKCE. The required redirect is the existing hosted `https://grocerr.vercel.app/`; the rebuild's OAuth callback is disabled, so a secure end-to-end sign-in is not yet available. Do not send authorization codes through chat or expose the unsafe callback.
- Initial connection checks, December 18: `SELECT 1` against the configured Neon database returned `1`; a read-only Meta phone lookup using the corrected phone ID returned HTTP 200. The initially configured WhatsApp business-account ID returned HTTP 400, Graph error 100/33; the corrected ID subsequently passed the check below. At that point no messages, orders, database schema changes or account writes had been performed.
- Real Swiggy sign-in and read-only MCP proof, December 18, 2026, using a temporary localhost callback with Karan's approval:

  ```text
  > python .scratch/swiggy-local-auth.py
  Client registration HTTP: 201
  Token exchange HTTP: 200
  Authenticated MCP initialize HTTP: 200
  Authenticated MCP tools/list HTTP: 200
  Read-only search available: True
  ```

  The access token was held in memory only and discarded when the helper exited. This proves authenticated provider access, not persistent Vercel sign-in, WhatsApp delivery or a product search.
- Vercel documents that runtime request logs include search parameters. Swiggy documents its authorization code in the redirect query string. Do not enable a live Vercel callback until authorization-code logging is prevented and sender consent, token storage and worker recovery are verified.
- A second localhost OAuth check on December 18 requested `response_mode=form_post`, but Swiggy returned the authorization code in the query string (`Authorization response mode: query`). The token exchange and authenticated MCP initialize and tool listing again returned HTTP 200. This does not make the Vercel callback safe.
- WhatsApp configuration checks, December 18: the corrected business-account ID's `phone_numbers` endpoint returned HTTP 200 and included the verified phone. The Meta app's WhatsApp subscription is active and subscribed to message events, and the business account reports the app subscribed. The webhook currently points to the older Render preview; no delivery or outbound message was tested.
- Swiggy credentials were saved encrypted in the approved `grocer_local_connection.credentials` Neon table after a successful local login. A fresh process loaded the encrypted connection and `tools/list` returned HTTP 200. Token refresh, WhatsApp account binding, hosted Vercel login and live WhatsApp delivery are not implemented.
- With Karan's approval, a new public Swiggy OAuth client was registered for the existing free Render backend callback on December 18. Registration returned HTTP 201 and the authorization endpoint redirected to the Swiggy login path. This does not yet prove a complete Render callback.
- After adding the connection vault, December 18, 2026, on newly created disposable PostgreSQL:

  ```text
  > python -m pytest tests/ -q
  ..........................................................               [100%]
  58 passed in 20.48s
  > python -m ruff check .
  All checks passed!
  ```
- Full synthetic suite against a newly created isolated PostgreSQL container, December 18, 2026:

  ```text
  > python -m pytest tests/ -q
  .........................................................                [100%]
  57 passed in 20.58s
  > python -m ruff check .
  All checks passed!
  ```

## December 17, 2026

- R2 is **in progress**. The injectable test application mounts Connect, a signed webhook, ordered PostgreSQL work and an OAuth callback. The default application leaves intake disabled; the configured entry point refuses to enable it. The synthetic journey reaches the callback, which deliberately fails closed by default; an explicitly injected synthetic-only consent path is tested separately; no account is connected.
- Local component checks used a newly created, synthetic-only PostgreSQL 16 Alpine Docker container without a host volume; the container was removed after the run. Four database URLs targeted separate test databases inside that container:

  ```text
  > python -m pytest tests/ -q
  .......................................                                  [100%]
  39 passed in 9.56s
  > python -m ruff check .
  All checks passed!
  > python .agents/skills/verify-grocer/verify.py
  doctor: started process 22484; GET /health {"status":"ok"}
  drive: GET / 200; CSS 200; JS 200; logo 200
  connect: POST /api/connect/start 404 (unconfigured)
  cleanup: owned server stopped; evidence: C:\Users\kwakh\AppData\Local\Temp\grocer-evidence-54lu3xeg
  ```

  An earlier combined run failed during container initialization with `FATAL:  the database system is shutting down`; the successful run waited for the final PostgreSQL startup before creating the second database.

- Additional synthetic recovery verification on December 17, 2026 used a fresh disposable PostgreSQL container. The first full-suite attempt reused state and failed (38 passed, 2 failed); the test shopper was isolated and the fresh-container rerun produced:

  ```text
  > python -m pytest tests/ -q
  ........................................                                 [100%]
  40 passed in 10.82s
  > python -m ruff check .
  All checks passed!
  ```

- Acknowledgement and encrypted pending-request verification, December 17, 2026, on a fresh disposable PostgreSQL container:

  ```text
  > python -m pytest tests/ -q
  .........................................                                [100%]
  41 passed in 11.12s
  > python -m ruff check .
  All checks passed!
  ```

  This does not prove pending-request resumption or OAuth activation. Expiration cleanup requires the application to be running; downtime can delay physical deletion.

- Synthetic sender-confirmed OAuth verification, December 17, 2026, on a fresh disposable PostgreSQL container:

  ```text
  > python -m pytest tests/ -q
  ...........................................                              [100%]
  43 passed in 13.06s
  > python -m ruff check .
  All checks passed!
  ```

  A signed synthetic button reply from the initiating sender activates encrypted tokens; a different sender, text confirmation and callback replay do not. An ambiguous synthetic exchange is not retried. The real confirmation-send adapter, consent-send crash race, and live providers were not verified. Migrations 014 and 015 are required for this test path.

- Review fixes, December 17, 2026, using fresh disposable PostgreSQL:

  ```text
  > python -m pytest tests/ -q
  ..............................................                           [100%]
  46 passed in 14.01s
  > python -m ruff check .
  All checks passed!
  ```

  Expired consent cleanup is independent of consent configuration. Tokens include a conservative absolute expiry, but refresh and all token-consuming operations remain unimplemented; do not use expired tokens. A confirmation arriving before its send is durably recorded is rejected without blocking subsequent work; its outcome remains fail-closed and the user may need to restart connection.

- Synthetic pending-handoff verification, December 17, 2026, on fresh disposable PostgreSQL:

  ```text
  > python -m pytest tests/ -q
  ..............................................                           [100%]
  46 passed in 14.20s
  > python -m ruff check .
  All checks passed!
  ```

  Pending requests are promoted atomically after sender confirmation into an ordered, encrypted, leased handoff. The synthetic test verifies no handoff before consent and reclaim after a stale lease. No R3 handler, durable consumer acknowledgement, shopping execution, provider write, or automatic shopper reply exists; the handoff remains stored until expiry. Consent-send outcomes that cannot be confirmed remain fail-closed, without retry.

- Pending safety review fixes, December 17, 2026, with fresh disposable PostgreSQL:

  ```text
  > python -m pytest tests/ -q
  .................................................                        [100%]
  49 passed in 15.89s
  > python -m ruff check .
  All checks passed!
  ```

  Pending handoff ordering now uses the original intake sequence. Startup recovery verifies encrypted legacy request bindings and restores sequence and readiness for connected shoppers; invalid or unresolvable records are quarantined and logged without their content. Consent activation is fenced by the live intake claim in the same transaction. Uncertain acknowledgements cannot reach handoff. No R3 consumer exists.

- Targeted pending and consent re-review fixes, December 17, 2026, on fresh disposable PostgreSQL:

  ```text
  > python -m pytest tests/ -q
  ...................................................                      [100%]
  51 passed in 20.84s
  > python -m ruff check .
  All checks passed!
  ```

  Handoff requires a recorded sent acknowledgement and validates decrypted event and shopper bindings. Consent activation rechecks its lease after lock waits and rolls back if stale. Synthetic tests also exercise an actual pre-016 schema upgrade through app startup. No production provider or R3 handler was exercised.

- Remaining release blockers: the configured production entry point remains disabled; synthetic-only consent activation is not production-qualified. Default OAuth callbacks fail closed without exchanging or storing credentials. The spec does not require matching the Swiggy account phone number. Token refresh and an R3 consumer for the pending handoff are not implemented. Consent-based activation has only a synthetic boundary implementation; the real WhatsApp confirmation adapter is not implemented. Ordinary text requests are encrypted and parked for up to 24 hours before a durable acknowledgement; the reply says automatic resumption is unavailable. Pre-send preparation is transactional and its rollback is tested. A synthetic outbound attempt followed by an OS process kill was tested; restart did not resend the uncertain effect. A send that may have happened is never retried and blocks later shopper work until expiration or manual reconciliation. Cleanup runs while the app is available, but process or database downtime can delay physical deletion past 24 hours. Disable request-target logging at every proxy and server: OAuth callbacks and webhook verification contain secrets in query strings. A shared guard checks the labeled test container, absence of host mounts, loopback port and designated database URLs; use only a newly created container. Real providers and hosted systems were not contacted. Do not expose this build to real traffic.

- R1 foundation: FastAPI serves `/health` and the retained landing page and assets. Connect, WhatsApp, shopping, database, provider integration and checkout are not implemented or verified. The retained page's external links and claims are not proof of rebuilt functionality.
- Local synthetic verification (Python 3.12.10, December 17, 2026):

  ```text
  > python -m pytest tests/ -q
  ...                                                                      [100%]
  3 passed in 0.23s
  > python -m ruff check .
  All checks passed!
  > python .agents/skills/verify-grocer/verify.py
  doctor: started process 10436; GET /health {"status":"ok"}
  drive: GET / 200; CSS 200; JS 200; logo 200
  connect: POST /api/connect/start 404 (not implemented)
  cleanup: owned server stopped; evidence: C:\Users\kwakh\AppData\Local\Temp\grocer-evidence-knqrua2q
  > tasklist /FI "PID eq 10436"
  INFO: No tasks are running which match the specified criteria.
  ```

  `result.txt` was read after cleanup and contained the health, page, asset and blocked Connect responses. This proves the HTTP entry point, not browser rendering or the Connect journey. No database, hosted service, live provider, or checkout was used. The ambient interpreter had FastAPI 0.115.6, Uvicorn 0.32.1, HTTPX 0.28.1, pytest 9.1.1 and Ruff 0.16.6; a fresh environment install was not checked. `python -m pip check` in that ambient environment reported unrelated existing langchain/langgraph and sse-starlette/starlette conflicts.

## Before R1

- Karan approved a complete application rebuild and requested the old implementation be removed in one cut.
- The old backend, tests, project verification skill, local schema scripts and deployment configuration have been removed from the working tree. The `web/` website has been restored for reuse, but its backend-dependent flows are not verified. The new backend has not been built; shopping cannot run.
- The previously applied migration files `001`–`010`, project documentation, Swiggy reference and Git history are retained. External databases, customer accounts and hosted services were not changed.
- The approved direction and work order are in [SPEC.md](SPEC.md) and [BUILD-TICKETS.md](BUILD-TICKETS.md). One Groq interpretation per ordinary shopping message is a target, not a verified result.
- No tests can verify the new app yet. Historical results and the old implementation remain in Git at `ecd3578`; they are not evidence that the rebuild works. No new live provider calls were made for the rebuild.
