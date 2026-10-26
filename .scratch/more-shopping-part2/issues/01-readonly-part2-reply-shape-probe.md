# 01: Temporary read-only Part 2 reply-shape probe

**What to build:** Expose a temporary, secret-protected, read-only diagnostic endpoint on the hosted service (disabled whenever hosted mode is off, zero writes) that calls `get_addresses`, `get_orders` (recent and active-only), and conditionally `get_delivery_status` / `track_order` (only when required arguments are returned) to record their exact redacted reply shapes — field names, primitive types, list lengths, and presence booleans only, zero personal data — so Tickets 02–05 build strictly against real Swiggy responses.

**Blocked by:** None (can start immediately).

**Status:** in-progress (local checks pass; awaiting approval to push, deploy, and run read-only probe once)

- [x] Diagnostic route rejects missing/wrong webhook secret with HTTP `403` and returns `404` when hosted mode is off.
- [x] Probe executes only read-only Swiggy calls (`get_addresses`, `get_orders`, and conditionally `get_delivery_status`/`track_order`) — zero writes, zero `report_error`, zero checkout calls.
- [x] Response emits only redacted structural metadata (field names, primitive types, list lengths, and boolean flags such as whether coordinates exist); never returns names, phones, addresses, coordinates, order IDs, item values, amounts, or tokens.
- [x] Synthetic tests cover secret rejection, disabled mode, zero write calls, and zero leakage of synthetic personal strings/coordinates/IDs.
- [x] Targeted pytest and Ruff pass locally. (`25 passed in 2.81s`; Ruff `All checks passed!`.)
- [ ] After separate operator approval to deploy and run once, the redacted reply shapes (confirming `lat`/`lng` availability, `activeOnly` behavior, and `get_orders` item fields) are recorded in `STATUS.md`.
