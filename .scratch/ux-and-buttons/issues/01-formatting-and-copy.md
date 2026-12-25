# 01: Formatting, header bugs, and short copy

**What to build:** Every reply screen renders with clean mobile structure — matching emoji bold headers on active address picker and order history, a divider before address/payment/limit details in **Checkout Review**, one short honest line for missing bill/ETA data, a single clean header on delivery tracking fallback, plain-English payment and address copy, and 1–2 line **Chat Help**, **Blocked Write**, and **Unsupported Read** replies instead of repeated 45-word essays. Consolidate the repeated read-error tuple in the shared session module.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Active delivery address picker renders with its `📍` bold header.
- [ ] Order history renders with its `📦` bold header (`Recent orders (N):`).
- [ ] **Checkout Review** inserts a visual divider before `Delivery address:` and uses plain-English payment text (`Chosen at real checkout (no card/OTP)`).
- [ ] Missing bill breakdown and missing ETA each collapse to 1 short honest line without inventing numbers.
- [ ] Delivery tracking fallback to latest order shows a single clean header (no double header).
- [ ] **Chat Help**, **Blocked Write**, and **Unsupported Read** replies are concise (1–2 short lines specific to each case).
- [ ] Active address confirmation is concise and drops jarring `"server restarts"` wording while staying honest about session behavior.
- [ ] Targeted tests and Ruff pass.
