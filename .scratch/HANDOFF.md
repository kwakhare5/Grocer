# Grocer rebuild handoff

Written December 17, 2026 at 10:32 UTC. These facts were current then; check branch and workspace state before acting.

Karan approved a full backend rebuild and wants work started in a new chat. Read [SPEC.md](../SPEC.md), [BUILD-TICKETS.md](../BUILD-TICKETS.md), [PRD.md](../PRD.md) and [STATUS.md](../STATUS.md). The existing `web/` website is retained for reuse, but its backend-dependent flows are unverified. No new backend is implemented. The integration branch is `grocer-cleanup-ai-proof`; temporary worktree branches merge into it, not `main`.

Previously applied migrations `001`–`010` have been restored unchanged; Git history and the Swiggy reference remain. Do not alter a real database, customer account or hosted service, make live provider calls, send Meta messages or enable checkout without separate authorization. Historical implementation and verification evidence remain in Git at `ecd3578` and are not proof of the new app.

## Suggested skills

- `implement-spec`, `tdd` and `using-git-worktrees` for the approved rebuild.
- `C:/Users/kwakh/.agents/library/verify-and-audit/create-verification-skill/SKILL.md` and `C:/Users/kwakh/.agents/library/verify-and-audit/maintain-verification-skill/SKILL.md` to recreate and maintain project verification.
