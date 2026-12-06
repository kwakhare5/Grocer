# 02: Complete bill verification, Budget Cap, and Cart Fingerprint

**What to build:** Pure, strict checkout verification rules that validate a complete all-in Swiggy bill in integer paise, enforce the default ₹1,000.00 **Budget Cap** (env-configurable, fail-closed, no chat override), and compute a deterministic SHA-256 **Cart Fingerprint** covering items, quantities, prices, availability, total, address, payment option, and connection snapshot.

**Blocked by:** 01 (Temporary read-only checkout capability probe) — to confirm exact bill/payment fields returned by Swiggy.

**Status:** ready-for-agent

- [ ] Strict INR-to-paise parser handles valid formats (`₹249`, `₹249.50`, `Rs. 249`, ints/floats) and rejects negative, NaN/Inf, empty, malformed, ambiguous, or non-INR strings.
- [ ] Bill verification requires non-empty cart, every item `isInStockAndAvailable == true`, zero missing/unavailable `billBreakdown.lineItems` values, verified `billBreakdown.toPay.value`, and exact paise match with `cartTotalAmount` when present.
- [ ] **Budget Cap** defaults to `₹1,000.00` (`100000` paise), accepts `₹1,000.00`, blocks `₹1,000.01`, allows server env override only, and fails closed on invalid/zero/negative env values.
- [ ] **Cart Fingerprint** changes deterministically whenever any bound field changes (item, sku, quantity, line price, availability, total, address, payment option, connection snapshot).
- [ ] Synthetic unit tests cover every valid case, boundary value, missing fee, mismatch, out-of-stock item, invalid env cap, and fingerprint drift case; targeted pytest and Ruff pass.
