# Grocer backend reset handoff

Work in the redesign checkout at C:/Users/kwakh/.codex/worktrees/grocer-redesign/Grocer on codex/grocer-redesign. D:/Grocer is a separate checkout. Start with PRD-REDESIGN.md, TECHNICAL-SPEC.md and BUILD-TICKETS.md. Karan approved the backend plan after the product and UX interview.

The existing preview is separate from this rebuild. Keep live checkout and tester writes closed. Use synthetic provider responses and disposable loopback PostgreSQL. A real Groq holdout, real account data, deployment and pilot actions require separate authorization.

Proceed in ticket order. Protect previously applied migrations, historical verification and needed rollback code. Remove customer-facing legacy routes only after the replacement passes parity. Preserve the existing untracked local skill and Codex settings.

G1 is complete. The disposable PostgreSQL baseline passed 285 tests. The synthetic holdout is frozen in .scratch/HOLDOUT.md. The attached worktree at C:/Users/kwakh/.codex/worktrees/grocer-backend-shared-slice/Grocer contains the unmerged G2 prototype. Keep it test-only. The signed prototype preserves clear reads alongside typed unresolved clauses. The remaining G2 blocker is independent grounding of an absolute quantity proposal. The read question “Is it three packs?” can otherwise reach an incorrect change offer. Resolve before running the real-model holdout with separate authorization.
