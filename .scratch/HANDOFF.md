# Grocer redesign handoff

Work in `C:/Users/kwakh/.codex/worktrees/grocer-redesign/Grocer` on `codex/grocer-redesign`. Read [STATUS.md](../STATUS.md), [TECHNICAL-SPEC.md](../TECHNICAL-SPEC.md), and [BUILD-TICKETS.md](../BUILD-TICKETS.md). The December 14 conversation and cleanup work is approved.

Preview runs `cb44a54`. Tester writes are closed. Use the approved tester and authorized live operations only. Pace live provider calls at least 25 seconds apart. Karan places the first real order before pilot invites.

Use disposable PostgreSQL and synthetic provider responses locally. Verify conversation behavior across whole journeys, including follow-ups and zero writes on unclear requests. Preserve project-local Upstash skill and settings. Record material results in STATUS.md.

Paused at Karan’s request on December 15. Local code commits: support `b88924e`, cart references `15f6987`, mixed cart proof `eda8492`. Contextual quantity edits require the previous one-pack cart reply to have been accepted by Meta within five minutes, plus an unchanged account, cart and pack. No hosted changes. Continue the shared conversation work and signed verification, then the live gates in BUILD-TICKETS.md.

Typed history and tracking reads are integrated at `1bbb0ca`. Independent review, nine focused order checks, Ruff and diff checks passed in the isolated worktree. Run the full integrated suite before any rollout. Some compound or narrow order requests still ask for clarification. Resume with shared support routing and broader safe interpretation, then complete live qualification.
