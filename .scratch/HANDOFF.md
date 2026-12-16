# Grocer local main handoff

Work in `D:/Grocer` on local `main`. Start with [STATUS.md](../STATUS.md), [TECHNICAL-SPEC.md](../TECHNICAL-SPEC.md), and [BUILD-TICKETS.md](../BUILD-TICKETS.md).

The current worker has local privacy screening, typed shopping intent, and a signed local proof of one combined cart update and one final bill. The shared path is qualification-only. A live read-only worker attempt recorded a catalog false positive before Groq dispatch. Qualify fresh privacy and shopper wording cases, then verify the integrated read-only path with the existing free Groq key and the approved Swiggy account. Keep independent live evidence separate from signed local tests. Checkout stays locked.

The previous holdout and draft read-only worker verifier are `.scratch/HOLDOUT.md` and `.scratch/verify-real-shared.py`. Use fresh examples for cases that have already informed the implementation, and keep credentials out of output. A predecessor test database credential was exposed in a prior tool output and flagged to Karan. Use only the disposable loopback database for tests.

The former worktree drafts and local evidence are archived in `.scratch/consolidation-archive`. The previous implementation and both redesign histories are reachable in Git. A push or deployment needs separate approval.
