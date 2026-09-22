# 04: Online cart verification and probe removal

**What to build:** Clean up the temporary capability-check route from ticket 02, extend the standalone live Groq evaluation with synthetic **Cart Lookup** phrases (paced >= 25 seconds apart), and — after operator approval to push/deploy — prove the real cart and bill reply through Telegram. Record dated redacted results and mark only proven checklist items done.

**Blocked by:** 03: End-to-end Cart Lookup and verified bill reply.

**Status:** ready-for-agent

- [x] Temporary capability-check route and probe-only tests are removed cleanly.
- [ ] Standalone live Groq evaluation includes synthetic **Cart Lookup** phrases (including Hinglish such as *"mera cart dikhao"*), runs paced >= 25 seconds apart, and passes with `0` write leaks. (Script updated; live run pending `GROQ_API_KEY` in shell.)
- [x] Full local pytest suite (disposable PostgreSQL) and Ruff pass after probe removal.
- [x] After operator approval to push/deploy, real cart/bill reply is verified in `@Grocerr_bot` and dated redacted evidence is recorded in `STATUS.md`.
- [x] Live checkout remains locked off, and Phase 3 / build-ticket checklists reflect only proven items.
