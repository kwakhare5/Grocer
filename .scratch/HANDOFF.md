# Grocer local main handoff

Work in `D:/Grocer` on local `main`. Start with [STATUS.md](../STATUS.md), [SPEC.md](../SPEC.md), and [BUILD-TICKETS.md](../BUILD-TICKETS.md).

The shared worker screens private text locally and asks Groq for a compact list of requests. Python builds and verifies the execution plan. The signed local list case proves one combined cart update and one final bill; the shared path is qualification-only. Checkout stays locked.

Use the maintained [verify-grocer skill](../.agents/skills/verify-grocer/SKILL.md) and its verifier, not the retired scratch script. [HOLDOUT.md](HOLDOUT.md) is historical wording, not a fresh corpus. Use fresh examples for cases that have informed the implementation, and keep credentials out of output. The disposable PostgreSQL container is `grocer-g3-postgres` on loopback, database `grocer_connect_test`.

The former worktree drafts and local evidence are archived in `.scratch/consolidation-archive`. The previous implementation and both redesign histories are reachable in Git. A push or deployment needs separate approval.

Resume at the G3 gate shown in [STATUS.md](../STATUS.md). Preserve the staged removal of `docs/swiggy-mcp/llms.txt`; the full reference is still used. Keep older routes until replacement parity. Live qualification uses the approved account and an existing saved address chosen in local state only. The verifier refuses non-read Swiggy calls, paces Groq requests at 35 seconds, and does not send to Meta.

Obsolete generated scratch files were removed after the verifier moved. Existing rollback and worktree archives, the parked patch, and historical proof were retained.
