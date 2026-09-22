# 01: Temporary read-only cart-write capability probe

**What to build:** Expose a temporary, secret-protected, read-only diagnostic endpoint on the hosted service (disabled whenever hosted mode is off, zero account writes) that records Swiggy's real `update_cart` and `clear_cart` input schemas plus the redacted key/type shape of one `search_products` product variation (confirming identifiers such as `spinId`, `skuId`, and `maxQuantity`).

**Blocked by:** None (can start immediately).

**Status:** in-progress (local synthetic checks passed; awaiting deploy approval for read-only online run)

- [x] Diagnostic route rejects missing/wrong webhook secret with HTTP `403` and returns disabled/unavailable when hosted mode is off.
- [x] Probe uses only read-only Swiggy calls (`tools/list`, plus `get_addresses` if needed and one read-only `search_products` call) — zero cart or account writes.
- [x] Response emits only redacted structural metadata (input schema property names/required flags, primitive types, and list lengths); never returns product names, prices, IDs, addresses, tokens, or personal data.
- [x] Synthetic tests cover secret rejection, disabled mode, zero write calls, and zero leakage of synthetic personal strings/numbers/IDs.
- [x] Targeted pytest and Ruff pass locally.
- [ ] After operator approval to deploy and run once, exact redacted shapes (including whether `update_cart` accepts or requires an address ID) are recorded in `STATUS.md`.
