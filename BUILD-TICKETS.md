# Grocer build tickets

Follow these in order, one small ticket at a time. The first goal is one real working journey for Karan, not the complete product. `SPEC.md` defines the agreed goal and safeguards.

## First journey: connect and find a product

1. **Check what exists.** Identify the available website, registered Swiggy callback, backend, database and WhatsApp setup needed for the first journey. Verify facts before relying on them; do not change hosted services.
2. **Connect Swiggy.** Build the simplest website sign-in and WhatsApp handoff on a phone or laptop. Verify the registered callback and test success, failure, expiry and replay. Store credentials securely.
3. **Confirm the WhatsApp owner.** Verify incoming events and link the pending Swiggy connection only after the sender's current button tap. Test wrong sender, expiry, replay and failed reconnect. Obtain authorization before a real WhatsApp send.
4. **Find one product.** Accept a simple request, use the default or only saved address, and read Swiggy for one available product with its pack and price. Ask if the address is ambiguous; report failures honestly. No AI, cart or account writes are required.
5. **Prove the journey.** With the necessary separate hosting and messaging approvals, demonstrate sign-in through a real WhatsApp product reply with Karan. Record real results separately from isolated synthetic tests, and provide a pilot disconnect procedure.

## Later

6. **Natural conversation:** Add Groq interpretation of everyday requests; Python validates and controls actions.
7. **Cart and bill:** Show the real cart and verified bill details; identify missing totals.
8. **Cart changes:** Add clearly requested products and quantities, then remove and clear, one step at a time. Show the updated cart; obtain approval for the first real account write.
9. **More shopping:** Support multiple items, addresses, order history, tracking, reorders and support as useful and supported.
10. **More users and privacy:** Prove account separation, disconnect, deletion and temporary-data cleanup before inviting others.
11. **Checkout:** Test complete bills, the exact confirmation tap, the ₹1,000 all-in default limit and uncertain-payment recovery. Keep live checkout disabled; Karan separately authorizes and places the first real order.
12. **Qualification:** Verify complete journeys, privacy and recovery. Agree on AI evaluation and budget before running it; ask before deployment changes, invitations or unapproved spending.
