# Phase 3: Cart and bill

**Draft: grill and approve this phase before building.** Depends on the first journey; natural-language integration follows phase 2.

## Ordered checklist

- [x] **Check capabilities:** Verify the Swiggy read interfaces and which bill amounts are actually returned; no account writes. Local proof: record response fields and errors without personal data.
- [x] **Read one cart:** Fetch and display an empty or populated cart. Local proof: empty, populated and provider failure cases are distinct; no stale success on failure.
- [x] **Show bill:** Display only verified amounts and explicitly identify missing totals. Local proof: missing fees or unavailable totals are never presented as a complete bill.
- [x] **Refresh:** Read the cart again when requested and handle changes and expired credentials. Local proof: the response reflects the new read, or explains failure.
- [x] **Online slice:** With required approvals, show the real cart and available verified bill through Telegram; record redacted evidence.

## Open for grilling

Decide display, unavailable charges, refresh and provider limitations. No cart changes or checkout in this phase.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
