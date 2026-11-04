# Grocer build tickets

Follow these in order, one small ticket at a time. The first goal is one real working journey for Karan, not the complete product. `SPEC.md` defines the agreed goal and safeguards.

Implementation documents are in `phases/`. Phase 1 captures the agreed flow; later phase documents are planning outlines, not approved detailed designs. Grill each later phase before implementation. Prove small modules locally, then take useful end-to-end slices online with separate approval.

## Phase order

Follow the linked checklists; later phases are drafts until grilled and approved.

- [x] [Phase 1: First journey](phases/01-first-journey.md)
- [x] [Phase 2: Natural conversation](phases/02-natural-conversation.md)
- [x] [Phase 3: Cart and bill](phases/03-cart-and-bill.md)
- [x] [Phase 4: Cart changes](phases/04-cart-changes.md)
- [x] [Phase 5: More shopping](phases/05-more-shopping.md)
- [ ] [Phase 6: Privacy and data cleanup](phases/06-privacy-and-more-users.md)
- [ ] [Phase 7: Checkout](phases/07-checkout.md)
- [ ] [Phase 8: Qualification](phases/08-qualification.md)

## First journey: connect and find a product

1. **Check provider prerequisites.** Identify the registered Swiggy callback, database and Telegram setup needed for the fresh first journey. Verify facts before relying on them; do not change hosted services or reuse the existing implementation.
2. **Connect Swiggy.** Build the simplest website sign-in and Telegram handoff on a phone or laptop. Verify the registered callback and test success, failure, expiry and replay. Store credentials securely.
3. **Confirm the Telegram owner.** Verify incoming events and link the pending Swiggy connection only after the sender's current button tap. Test wrong sender, expiry, replay and failed reconnect. Obtain authorization before a real Telegram send.
4. **Find one product.** Accept a simple request, use the default or only saved address, and read Swiggy for one available product with its pack and price. Ask if the address is ambiguous; report failures honestly. No AI, cart or account writes are required.
5. **Prove the journey.** With the necessary separate hosting and messaging approvals, demonstrate sign-in through a real Telegram product reply with Karan. Record real results separately from isolated synthetic tests, and provide a pilot disconnect procedure.

## Later

6. **Natural conversation:** Add Groq interpretation of everyday requests; Python validates and controls actions.
7. **Cart and bill:** Show the real cart and verified bill details; identify missing totals.
8. **Cart changes:** Add clearly requested products and quantities, then remove and clear, one step at a time. Show the updated cart; obtain approval for the first real account write.
9. **More shopping:** Support multiple items, addresses, order history, tracking, reorders and support as useful and supported.
10. **More users and privacy:** Prove account separation, disconnect, deletion and temporary-data cleanup before inviting others.
11. **Checkout:** Test complete bills, the exact confirmation tap, the ₹1,000 all-in default limit and uncertain-payment recovery. Keep live checkout disabled; Karan separately authorizes and places the first real order.
12. **Qualification:** Verify complete journeys, privacy and recovery. Agree on AI evaluation and budget before running it; ask before deployment changes, invitations or unapproved spending.
