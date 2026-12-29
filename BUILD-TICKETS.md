# Grocer build plan

Follow these steps in order, one small step at a time. The first goal is one working path for Karan, not the full product. `SPEC.md` holds the goal and safety rules.

Detailed notes live in `phases/`. Phase 1 covers the agreed flow. Later phase files started as outlines and were reviewed before building. Prove small parts locally first, then run real checks online with separate approval.

## Phase order

- [x] [Phase 1: First working path](phases/01-first-journey.md)
- [x] [Phase 2: Natural conversation](phases/02-natural-conversation.md)
- [x] [Phase 3: Cart and bill](phases/03-cart-and-bill.md)
- [x] [Phase 4: Cart changes](phases/04-cart-changes.md)
- [x] [Phase 5: More shopping](phases/05-more-shopping.md)
- [x] [Phase 6: Privacy and data cleanup](phases/06-privacy-and-more-users.md)
- [x] [Phase 7: Checkout](phases/07-checkout.md)
- [x] [Phase 8: Final checks](phases/08-qualification.md)

## First working path: connect and find a product

1. **Check setup.** Confirm the Swiggy callback URL, database, and Telegram setup needed for the first path. Check facts before relying on them. Do not change hosted services or reuse the old app.
2. **Connect Swiggy.** Build a simple website sign-in and Telegram link flow for phone or laptop. Check the callback URL and test success, failure, expiry, and replay. Save logins encrypted.
3. **Confirm the Telegram owner.** Check incoming events and link the pending Swiggy login only after the sender taps confirm. Test wrong sender, expiry, replay, and failed reconnect. Get approval before sending a real Telegram message.
4. **Find one product.** Take a simple request, use the default or only saved address, and read Swiggy for one available product with its pack size and price. Ask if the address is unclear. Report errors plainly. No AI, cart, or account edits needed yet.
5. **Prove it works.** With separate hosting and messaging approval, show sign-in through a real Telegram product reply with Karan. Keep real results separate from local test results, and document how to disconnect.

## Later steps

6. **Natural chat.** Add Groq so everyday messages are understood. Python checks the output and runs actions.
7. **Cart and bill.** Show the real cart and Swiggy bill. Call out any missing totals.
8. **Cart edits.** Add clearly requested items and quantities, then remove and clear, one step at a time. Show the updated cart. Get approval before the first real cart change.
9. **More shopping.** Add multiple items, addresses, order history, tracking, reorders, and support where Swiggy supports them.
10. **Privacy and more users.** Prove account separation, disconnect, deletion, and temporary data cleanup before inviting others.
11. **Checkout.** Test full bills, confirm button taps, the `₹1,000` default spending limit, and unconfirmed payment recovery. Keep live ordering turned off. Karan separately approves and places the first real order.
12. **Final checks.** Test full flows, privacy, and recovery. Agree on AI test limits and budget before running them. Ask before deploys, invites, or unapproved spending.
