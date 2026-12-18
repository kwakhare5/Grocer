# Grocer rebuild handoff

Updated December 18, 2026. Check branch and workspace state before acting. Karan approved the thin end-to-end milestones in BUILD-TICKETS.md and asked to work in D:/Grocer. Groq smoke passed; authenticated Swiggy MCP access remains outstanding. See STATUS.md.

`D:/Grocer` contains the local main checkout and search-response parser. The two previously referenced Capy worktrees were removed after Karan authorized discarding other worktree changes; their uncommitted experiments were not integrated here. Do not claim those experiments survived. D:/Grocer's two local commits and configuration were preserved.

R2 is partial. See `STATUS.md` for synthetic journey proof and critical gaps. The injectable test app mounts signed intake, the durable queue, worker and Connect/OAuth; the default app leaves them disabled and the configured entry point refuses activation. Default callbacks fail closed; synthetic-only sender-confirmed activation has been added but its real confirmation-send adapter and complete safety review remain outstanding. Do not expose this build to real traffic. Disposable PostgreSQL testing was separately authorized; no hosted services or existing databases were used.

The synthetic worker recovery test now kills the worker process after it reaches the outbound boundary and verifies that restart does not resend the uncertain effect. Encrypted parking and acknowledgement of ordinary text are implemented in `app/worker.py` with migration `014_pending_requests.sql`; an ordered, leased pending-request handoff is implemented but no R3 handler or durable consumer acknowledgement exists; consent-based OAuth activation is tested only with a scripted confirmation boundary and must not be enabled for production; see STATUS.md. The account-phone equality claim is not a spec requirement: initiating-chat consent must be established before activation.

Review fixes add absolute encrypted token expiry, cleanup even when consent is disabled, sender-binding verification, and acknowledgements that do not ask already-linked senders to connect. Refresh is not implemented; no token-consuming path is enabled. A button arriving while its send is not durably confirmed is rejected and does not block later work; reconnection may be required.

Pending handoff uses intake sequence rather than timestamp/hash ordering. Existing rows without sequence are recovered on app startup after validating their encrypted event and sender bindings; corrupt or unresolvable rows are quarantined with content-free logs. Consent activation locks and checks the exact live intake claim. An uncertain acknowledgement cannot be handed to R3.

Targeted re-review: handoff requires the original outbound acknowledgement effect to be sent and validates decrypted event and shopper bindings even for sequenced rows. Consent checks the claim lease again after lock waits and rolls back stale activation. A synthetic pre-016 database upgrade through app startup is tested.

Karan approved a full backend rebuild. Read [SPEC.md](../SPEC.md), [BUILD-TICKETS.md](../BUILD-TICKETS.md), [PRD.md](../PRD.md) and [STATUS.md](../STATUS.md). R1 adds a local FastAPI health endpoint and serves the retained `web/` website; backend-dependent flows remain unimplemented. Tests, setup and a project-local verification skill are present. Karan authorized this R1 push to `main`; future pushes require authorization. The earlier `grocer-cleanup-ai-proof` direction is superseded.

Previously applied migrations `001`–`010` remain unchanged; Git history and the Swiggy reference remain. Karan requested real Groq and read-only Swiggy testing when feasible; follow the qualification and free-tier safeguards in SPEC.md. Do not alter a real database, customer account or hosted service, send Meta messages or enable checkout without separate authorization. Historical implementation and verification evidence remain in Git at `ecd3578` and are not proof of the new app.

## Suggested skills

- `implement-spec`, `tdd` and `using-git-worktrees` for the approved rebuild.
- `C:/Users/kwakh/.agents/library/verify-and-audit/create-verification-skill/SKILL.md` and `C:/Users/kwakh/.agents/library/verify-and-audit/maintain-verification-skill/SKILL.md` to recreate and maintain project verification.
