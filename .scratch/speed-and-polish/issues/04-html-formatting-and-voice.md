# 04: Telegram HTML formatting and crisp friendly voice

**What to build:** Format normal Telegram replies using safe Telegram HTML (`<b>` headers/totals, escaped Swiggy text, clean spacing) and tighten reply wording into one short, calm, friendly voice without ever letting AI rewrite prices, items, or totals.

**Blocked by:** None (can start immediately).

**Status:** done

- [x] Normal `sendMessage` replies pass `parse_mode: 'HTML'` (never on `answerCallbackQuery` popups), and every dynamic Swiggy value (product names, variants, address labels, order items, status lines) is escaped with `html.escape(..., quote=False)`.
- [x] Product, cart/bill, order, tracking, address, and reorder-preview replies use clean bold headers/totals and compact spacing while preserving 100% of verified numbers and pack sizes.
- [x] Greetings, empty states, errors, and confirmations keep a concise, friendly, consistent tone (zero chatty filler).
- [x] Targeted pytest and Ruff pass, proving HTML escaping on special characters (`<`, `>`, `&`), `parse_mode` presence on `sendMessage` only, and intact existing behavior.
