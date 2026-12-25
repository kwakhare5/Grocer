# 02: Missing shortcuts and friendly expired-button hints

**What to build:** Add the genuinely missing exact 1-word shortcuts (`checkout`, `menu`, `start`) alongside the existing shortcuts (`cart`, `orders`, `address`, `addresses`, `help`, `track`) so they bypass the language model immediately (privacy blocking still runs first), and make expired inline buttons return a concise 1-line hint telling the customer which short word to send next instead of a vague dead end.

**Blocked by:** None (can start immediately).

**Status:** ready-for-agent

- [ ] Exact whole-message shortcuts `checkout`, `menu`, and `start` route without calling Groq (existing shortcuts remain intact).
- [ ] Messages containing phone numbers or emails are still blocked before shortcut matching.
- [ ] Multi-word or mixed sentences continue going to the language model.
- [ ] Expired button taps for address, cart, reorder, tracking, and **Checkout Review** return clear 1-line retry hints with zero Swiggy writes.
- [ ] Targeted tests and Ruff pass.
