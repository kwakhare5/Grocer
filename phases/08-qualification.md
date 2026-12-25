# Phase 8: Qualification

**Draft: grill and approve this phase before implementation.** Depends on the features being qualified; basic checks still happen in each earlier phase.

## Ordered checklist

- [x] **Set acceptance:** Agreed single-user pilot scope (`LIVE_CHECKOUT_ENABLED=false`), 100% local suite + Ruff, 0 write/privacy leaks, free-tier Groq baseline (`35/36`, `97.2%`, 2026-12-25).
- [x] **Local journeys:** Full synthetic suite green on disposable PostgreSQL (`338 passed in 30.05s`, Ruff `All checks passed!`, 2026-12-25).
- [x] **Provider qualification:** Read-only live HTTP checks passed (Vercel `200`/`307`, all 5 `/internal/*-probe` routes `404`, unauthenticated webhook `403`, 2026-12-25); live Groq baseline reused from 2026-12-25. Real Swiggy writes/sends not executed.
- [x] **Operational readiness:** Added `docs/runbook.md` and updated `docs/data-inventory.md` (`grocer_checkout_attempts` + 2026-12-25 key decision). Neon row counts and Render env vars were not re-checked live in this session.
- [x] **Release decision:** Karan chose to keep the single-user pilot in safe mode (`LIVE_CHECKOUT_ENABLED=false`) on 2026-12-25. Open gaps (0-order shapes, missing verbatim Telegram replies, manual Render deploy) are documented in `STATUS.md`; real orders require separate future approval.

## Open for grilling

Decide exact test coverage, thresholds, operational ownership and release criteria. A synthetic pass is not real-provider proof.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
