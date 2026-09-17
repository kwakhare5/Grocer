# 03: End-to-end Cart Lookup and verified bill reply

**What to build:** Deliver the full read-only **Cart Lookup** journey from everyday chat to a **Grounded Reply** using the real `get_cart` schema recorded in ticket 02. Route cart and bill questions out of **Unsupported Read** via **Interpretation**, fetch the live cart from Swiggy (reusing address selection only if required), display verified items and bill lines only, explicitly flag any missing fees or totals, and keep populated, empty, expired/refresh-failed, rate-limited, and failed replies strictly distinct with no stale fallback.

**Blocked by:** 02: Temporary read-only cart capability check.

**Status:** ready-for-agent

- [ ] **Interpretation** validates `cart_lookup` with no query or prompt text and rejects extra/tool fields; cart/bill questions map to `cart_lookup`, orders/tracking/support stay **Unsupported Read**, and cart/order/account edits stay **Blocked Write**.
- [ ] **Chat Help** and **Unsupported Read** replies accurately reflect that carts and bills are now supported while orders, tracking, support, and cart/order changes are not.
- [ ] `get_cart` parser follows the exact redacted schema recorded in ticket 02; `success: false`, `isError: true`, or malformed data raises a Swiggy tool error.
- [ ] Confirmed empty cart replies `"Your Swiggy cart is empty."`; populated cart lists verified items (name, pack/quantity, and line price when present) plus verified bill lines actually returned.
- [ ] Missing, null, non-numeric, non-finite, or negative fees/totals (or an absent bill section) are explicitly flagged as unavailable — never rendered as `₹0` or summed into a fake final total.
- [ ] Distinct replies for populated cart, empty cart, expired/refresh-failed connection, rate limit, and provider/format error; repeated cart requests always fetch fresh Swiggy data with no stale fallback.
- [ ] Address selection runs only if ticket 02 confirms `get_cart` requires an address identifier.
- [ ] Full synthetic pytest suite (disposable local PostgreSQL + HTTP boundary fakes) and Ruff pass.
