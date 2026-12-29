# Phase 3: Cart and bill

**Done (2026-12-23):** Local synthetic suite (`185 passed`), Ruff, live read-only `get_cart` probe (removed, `HTTP 404`), and live `"show my cart"` reply in `@Grocerr_bot` are recorded in `STATUS.md`.

## Ordered checklist

- [x] **Check capabilities:** Verify the Swiggy read interfaces and which bill amounts are actually returned; no account writes. Local proof: record response fields and errors without personal data.
- [x] **Read one cart:** Fetch and display an empty or populated cart. Local proof: empty, populated and provider failure cases are distinct; no stale success on failure.
- [x] **Show bill:** Display only verified amounts and explicitly identify missing totals. Local proof: missing fees or unavailable totals are never presented as a complete bill.
- [x] **Refresh:** Read the cart again when requested and handle changes and expired credentials. Local proof: the response reflects the new read, or explains failure.
- [x] **Online slice:** With required approvals, show the real cart and available verified bill through Telegram; record redacted evidence.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
