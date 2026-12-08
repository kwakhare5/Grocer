# Grocer Product Requirements

## Goal and audience

Grocer lets regular Swiggy Instamart shoppers build, pay for, and track a grocery order in English over WhatsApp. It makes repeat grocery shopping easier by preserving what the shopper asked for and making reordering simple. The full scope ships together. Start with a small invite list after the first verified order and expand toward 35 users based on actual pilot results.

## Connect and manage addresses

- Connect the shopper's own Swiggy account through the allowlisted Grocer Vercel URL. Refresh the session when possible, otherwise offer a new connect link.
- List, select, add, and delete saved addresses. Explain that changing an existing address requires adding a new one and then deleting the old one.
- When the address changes, preserve the intended list, recheck stock and prices, and show the differences. Ask before replacing any item.

## Shop and reorder

- Search by product and pack size. Show live price and availability for the selected address.
- Add, remove, change quantities, and clear the cart. Read the current cart before writing because the update replaces the full cart. If an outside edit is detected during the flow, pause and show the latest cart before overwriting anything.
- Show items, quantities, delivery address, all fees, and the full total before asking for approval.
- Let shoppers look up past orders and build a cart from past orders or Swiggy's frequently ordered items. Verify current prices and availability.

## Checkout and payment

- Show the available UPI option. Require a WhatsApp button tap to approve the exact items, quantities, delivery address, payment choice, and full total. A text reply cannot approve checkout.
- Apply the ₹1,000 cap to the entire approved checkout, including fees and every store. Ask the shopper to edit the cart if it exceeds the cap.
- Approval expires after 10 minutes. Any change to an approved detail invalidates the button. Show the new bill and ask for a new tap. Duplicate taps cannot start another checkout.
- Hand off payment to Swiggy's UPI flow. Confirm the order only when Swiggy confirms it. While payment is pending, check its status and tell the shopper what is known. Block additional orders and payment attempts for that checkout.
- Before offering a retry, reconcile against order history, the current cart, and available payment status. Explain a confirmed failure in plain English. If the result remains unclear, keep retries blocked.
- For a multi-store cart, show each store's order result. If only part succeeds, offer a fresh approval for the failed part only after verifying it has no order and no pending payment.

## Track and get help

- Show order history, current status, and the latest available delivery estimate. Send each reported milestone once for orders placed through Grocer. Let shoppers switch those messages off.
- Explain failures in plain English without exposing credentials, internal IDs, or raw errors. Help the shopper prepare an error report for Swiggy and let them choose whether to send it.
- Return an honest unsupported reply for unavailable actions. For cancellation, direct the shopper to Swiggy customer care at 080-67466729, as listed in the Instamart order-history reference.

## Personalization and privacy

- Ask once before using past orders for personalized suggestions. A shopper can skip or turn off personalization and still request history or reorder directly.
- Look up history when needed for a suggestion. Keep the opt-in setting and only the preferences the shopper explicitly asks to remember. Let shoppers see, change, and delete those preferences.
- Wipe Grocer chat messages after 24 hours. On “delete my data,” clear Grocer's saved data and disconnect Swiggy. During an active order, delete chat and preferences immediately, explain any data kept to resolve payment or delivery, and remove it once resolved. Explain that records held by Swiggy are separate.

## Out of scope

Cancellation inside Grocer, direct address editing, coupons, refunds, returns, tipping, ratings, Swiggy One, Food, Dineout, Scenes, recipe planning, separate fee warnings, Hinglish, sending orders to someone else, COD, and expansion beyond the pilot size.

## External checks

The [Swiggy Instamart reference](https://mcp.swiggy.com/builders/docs/reference/instamart/) listed 16 tools on Dec 8, 2026. Confirm the account-specific tool and payment availability, production access, and applicable order and gateway limits before inviting shoppers.

- Use only the payment options returned for the current cart. Follow Swiggy's polling intervals and confirm only after terminal payment success if Swiggy has not already confirmed the order.
- Order history covers the last 15 days. Use Swiggy's Go To Items alongside order history when the shopper has opted in to suggestions.
- Live tracking requires delivery coordinates, which the published address and order-history schemas do not guarantee. Structured delivery polling uses order and address IDs, and live ETA may be disabled on some accounts. Verify the fallback before promising live ETA.
- Honor HTTP 429 Retry-After. If a cart update is unconfirmed, read the cart before retrying.

## Acceptance and launch

- Record proof for each agreed journey. Test reconnect, address changes, outside cart edits, stale approvals, the cap, duplicate taps, pending and failed UPI, uncertain results, partial orders, duplicate delivery events, opt-out, data expiry, and deletion during an active order.
- Karan completes the first real order and checks the bill, UPI payment, receipt, and tracking before invitations begin. Confirm that invited shoppers can connect under the approved Swiggy setup.
- During the pilot, measure whether shoppers can build an accurate cart and complete an order without help, and whether they return for a second shop.
