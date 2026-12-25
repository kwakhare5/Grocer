# 04: Picker text lists, quantity guard, cache reuse, and product/cart buttons

**What to build:** Every picker (ambiguous add, ambiguous remove, **More options**, addresses, active orders) shows the full numbered list in message text with short numbered buttons below so pack sizes, prices, and addresses are never cut off. **Product Lookup** adds `Add 1`, `More options`, and `Cart` buttons (0 extra Swiggy calls for alternatives). Adding ≥ 4 units (or stacking total cart quantity past 4) requires a quick confirmation button (`Add <qty>` / `Cancel`), the language model prompt never infers quantity from pack size, `add` reuses the 5-minute address cache and notes stacked quantities (`now N in cart`), and **Cart Lookup** / post-add / post-remove replies attach `−1`, `+1`, and `Remove` rows for 1–3 items plus `Review checkout` and `Clear cart` (summary buttons + 1-line edit hint for 4+ items).

**Blocked by:** 01: Formatting, header bugs, and short copy; 02: Missing shortcuts and friendly expired-button hints; 03: Universal Cancel buttons and starter quick-action buttons.

**Status:** ready-for-agent

- [ ] All pickers (add, remove, **More options**, addresses, active orders) show the full numbered list in message text with short numbered buttons below, never cutting off pack size, price, or address.
- [ ] **Product Lookup** attaches `Add 1`, `More options`, and `Cart` buttons; tapping `More options` shows up to 3 alternatives from the cached search result with zero extra Swiggy calls.
- [ ] Strict quantity rule in Groq prompt (never infer quantity from pack size like `"500ml"` or `"pack of 4"`), plus confirmation button (`Add <qty>` / `Cancel`) when adding `>= 4` units or when stacked cart quantity exceeds `4`.
- [ ] Cart add reuses the 5-minute address cache and clearly notes stacked quantities (`now N in cart`).
- [ ] **Cart Lookup** and post-add/post-remove replies with 1–3 items attach `−1`, `+1`, and `Remove` buttons per item plus `Review checkout` and `Clear cart`.
- [ ] **Cart Lookup** and post-add/post-remove replies with 4+ items omit per-item buttons and show `Review checkout`, `Clear cart`, and a 1-line edit hint.
- [ ] All cart button actions reuse existing read-before-write and **Uncertain Write** safeguards; `LIVE_CHECKOUT_ENABLED=false` stays enforced.
- [ ] Full local test suite (disposable PostgreSQL) and Ruff pass, and redacted proof is recorded in `STATUS.md`.
