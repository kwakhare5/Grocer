# Grocer redesign handoff

Work in `C:/Users/kwakh/.codex/worktrees/grocer-redesign/Grocer` on `codex/grocer-redesign`. Read [STATUS.md](../STATUS.md), [TECHNICAL-SPEC.md](../TECHNICAL-SPEC.md), and [BUILD-TICKETS.md](../BUILD-TICKETS.md). The December 14 conversation and cleanup work is approved.

Preview runs `cb44a54`. Tester writes are closed. Use the approved tester and authorized live operations only. Pace live provider calls at least 25 seconds apart. Karan places the first real order before pilot invites.

Use disposable PostgreSQL and synthetic provider responses locally. Verify conversation behavior across whole journeys, including follow-ups and zero writes on unclear requests. Preserve project-local Upstash skill and settings. Record material results in STATUS.md.

Paused at Karan’s request. Local commits `caa6f11` and `3cd87d3` improved combined reads. The integration suite passed 272 tests. The next slice is a trusted cart reference across turns, using the existing fresh cart and write-claim checks. Cover stale cart state and a competing product prompt before enabling any contextual edit. A turn asking for more options on a previous result plus a new search still asks which product. No hosted changes in this pass.
