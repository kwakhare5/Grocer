# Grocer terms

Grocer is a personal Telegram shopping assistant for Swiggy Instamart. Swiggy is the source of truth for products, prices, addresses, carts, and orders.

## Plain names

**Confirmed connection.**
A Swiggy login that the Telegram owner linked by tapping confirm. It stays encrypted until disconnect.
Avoid: session, login token, linked account.

**Pending connection.**
A Swiggy sign-in waiting in memory for the Telegram owner to tap confirm before it expires.
Avoid: draft session, temp login.

**Message intent.**
What a customer message means, read by the AI and checked by Python before any shopping action runs.
Avoid: command, AI action, tool call.

**Product lookup.**
A read-only Swiggy search for one clear item, such as asking its price, pack size, or stock.
Avoid: order request, cart lookup.

**Follow-up question.**
A reply asking the user to narrow a vague request, pick one item, or split a list larger than 3 items before calling Swiggy.
Avoid: fallback, error.

**Blocked change.**
A clear refusal for any request to place an order, pay, override the spending limit, set an exact cart quantity, combine cart changes with checkout, change account data, or skip confirmation rules.
Avoid: unsupported read, failed search.

**Cart lookup.**
A read-only Swiggy call to view the current cart and bill amounts.
Avoid: order preview, checkout, cart check command.

**Unsupported action.**
A clear reply for something Swiggy does not offer or Grocer has not built yet, such as refunds or support chat.
Avoid: blocked write, error.

**Chat help.**
A short reply to greetings, thanks, or questions about what Grocer can do, without calling Swiggy.
Avoid: fallback, small talk handler.

**Real Swiggy reply.**
A shopping answer built only from current Swiggy data, never invented or rewritten by the AI.
Avoid: AI summary, generated price.

**Cart change.**
Adding or removing a few clear items in the Swiggy cart, checked by reading the cart before and after.
Avoid: order, checkout, blind update.

**Cart clear.**
Emptying the whole Swiggy cart. Allowed only after tapping a fresh confirm button.
Avoid: reset, delete cart.

**Unconfirmed change.**
A cart change whose final state could not be confirmed with Swiggy. Grocer never retries it automatically or calls it done.
Avoid: failed write, success with warning.

**Selected address.**
The saved Swiggy address chosen in memory for searches and cart updates. It does not change your default address in Swiggy.
Avoid: default address, saved edit.

**Order lookup.**
A read-only request for recent orders or delivery status, fetched live and never stored or sent to the AI.
Avoid: cached history, tracking alert.

**Reorder preview.**
A read-only check of stock and current prices for items from a past order. Nothing is added until you tap confirm.
Avoid: instant reorder, blind copy.

**Checkout review.**
A summary showing the real bill, delivery address, payment note, and confirm button before any order can be placed.
Avoid: draft order, instant buy.

**Cart check code.**
A code calculated from the items, quantities, prices, stock, total, address, payment option, and login state. It stops an order if anything changed after review.
Avoid: cart ID, session hash.

**Spending limit.**
The highest total including fees that Grocer allows for one order (`₹1,000` by default).
Avoid: soft limit, subtotal limit.

**Checkout gate.**
The three checks required before placing an order. First, a valid button tap. Second, a real bill within the spending limit matching the cart check code. Third, live checkout turned on.
Avoid: flag check, prompt guard.

**Unconfirmed order.**
An order or payment attempt whose result could not be confirmed with Swiggy. Repeat orders are blocked until it is sorted out.
Avoid: failed order, retryable payment.

**Disconnect.**
Unlinking a Swiggy login from Grocer after tapping confirm. Grocer deletes the saved login and clears the selected address.
Avoid: logout, reset.

**Turned off.**
Live ordering held shut by default so no real order can be placed until approved separately.
Avoid: broken, dry-run only.
