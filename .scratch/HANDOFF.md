# Grocer rebuild handoff

Updated December 17, 2026. Check branch and workspace state before acting.

Karan approved a full backend rebuild. Read [SPEC.md](../SPEC.md), [BUILD-TICKETS.md](../BUILD-TICKETS.md), [PRD.md](../PRD.md) and [STATUS.md](../STATUS.md). R1 adds a local FastAPI health endpoint and serves the retained `web/` website; backend-dependent flows remain unimplemented. Tests, setup and a project-local verification skill are present. Karan authorized this R1 push to `main`; future pushes require authorization. The earlier `grocer-cleanup-ai-proof` direction is superseded.

Previously applied migrations `001`–`010` have been restored unchanged; Git history and the Swiggy reference remain. Do not alter a real database, customer account or hosted service, make live provider calls, send Meta messages or enable checkout without separate authorization. Historical implementation and verification evidence remain in Git at `ecd3578` and are not proof of the new app.

## Suggested skills

- `implement-spec`, `tdd` and `using-git-worktrees` for the approved rebuild.
- `C:/Users/kwakh/.agents/library/verify-and-audit/create-verification-skill/SKILL.md` and `C:/Users/kwakh/.agents/library/verify-and-audit/maintain-verification-skill/SKILL.md` to recreate and maintain project verification.
