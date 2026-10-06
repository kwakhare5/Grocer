# 01: Temporary read-only Phase 5 capability probe

**What to build:** Expose a temporary, secret-protected, read-only diagnostic endpoint on the hosted service (disabled whenever hosted mode is off, zero account writes) that calls Swiggy's `tools/list` and records every advertised Instamart MCP tool name and its redacted input schema (property names, types, required flags, and total tool count) so Phase 5 Part 2 is scoped strictly to what Swiggy actually supports.

**Blocked by:** None (can start immediately).

**Status:** in-progress (code complete; DB-backed tests and live probe pending)

- [x] Diagnostic route rejects missing/wrong webhook secret with HTTP `403` and is disabled/unavailable when hosted mode is off.
- [x] Probe calls only `tools/list` — zero `tools/call`, zero cart writes, zero account reads/writes.
- [x] Response emits only redacted structural metadata (tool names, input schema property names, types, required flags, and total count); never returns personal data, addresses, IDs, prices, tokens, or sample values.
- [ ] Synthetic tests cover secret rejection, disabled mode, zero write/tool calls, and zero leakage of synthetic personal strings. *(Written; 4 DB-backed tests skipped until Docker/disposable PostgreSQL is running.)*
- [ ] Targeted pytest and Ruff pass locally. *(Ruff passed; pytest: `19 passed, 6 skipped`.)*
- [ ] After separate operator approval to deploy and run once, the complete redacted tool list (highlighting any address, order history, tracking, reorder, or support tools) is recorded in `STATUS.md`.
