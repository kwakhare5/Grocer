# 02: Temporary read-only cart capability check

**What to build:** Add a temporary, secret-protected read-only diagnostic endpoint so we can inspect Swiggy's real `get_cart` contract using the existing hosted connection without pasting credentials or encryption keys into chat. It returns only redacted structural metadata (required argument names, response field names, primitive types, list lengths, and error codes/flags — zero personal data, item names, prices, addresses, or tokens) and is removed in ticket 04 once recorded.

**Blocked by:** 01: Faster, rate-limit-safe Swiggy transport.

**Status:** ready-for-agent

- [x] Endpoint rejects missing or mismatched webhook secret using constant-time comparison and is disabled when hosted mode is off.
- [x] Calls only read-only Swiggy tools (`tools/list`, `get_addresses` only if `get_cart` requires an address identifier, and one `get_cart` call); zero write tools can be called.
- [x] Redaction strips all string values, numbers, IDs, addresses, product names, and prices — outputting only keys, primitive types, list lengths, and error codes/flags.
- [x] Synthetic tests verify auth rejection, disabled-mode rejection, and zero personal-value leakage even when mock responses contain realistic names, addresses, prices, and IDs.
- [ ] After operator approval to push/deploy, run once online and record the redacted `get_cart` input schema, response shape, and error details in `STATUS.md`.
