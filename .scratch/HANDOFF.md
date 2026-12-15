# Grocer isolated backend qualification handoff

Work in `C:/Users/kwakh/.codex/worktrees/grocer-backend-shared-slice/Grocer` on `codex/grocer-backend-shared-slice`. Read this branch’s [STATUS.md](../STATUS.md) and the approved `TECHNICAL-SPEC.md` and `BUILD-TICKETS.md` at `a8723cf` in the sibling `grocer-redesign/Grocer` checkout. Its `.scratch/HOLDOUT.md` contains the frozen synthetic holdout.

The isolated signed G2 regression now answers the cart quantity question from a fresh cart read even when the first interpretation returns a valid change proposal. An exact change still requires agreement on the effect and a physical confirmation tap. Unclear interpretations issue no change offer.

Use scripted providers and disposable loopback PostgreSQL locally. Keep this prototype out of the preview deployment. Preview remains at `cb44a54` with tester writes closed and checkout locked. The G3 real Groq holdout needs separate authorization. Real account data and deployment also require separate authorization. Karan places the first real order.
