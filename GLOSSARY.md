# Grocer

Grocer is a personal Telegram shopping assistant for Swiggy Instamart. Swiggy is the source of truth for products, prices, addresses, carts, and orders.

## Language

**Confirmed Connection**:
A Swiggy account authorization that the Telegram owner explicitly linked by tapping the confirmation button, kept encrypted until disconnect.
_Avoid_: Session, login, linked account

**Pending Connection**:
A Swiggy sign-in waiting in memory for the Telegram owner's confirmation tap before it expires.
_Avoid_: Draft session, temp login

**Interpretation**:
The structured meaning extracted from a single customer message before any shopping action is taken.
_Avoid_: Command, AI action, tool call

**Product Lookup**:
A read-only Swiggy search for one clear item, including questions about price, pack size, availability, or soft statements like needing milk.
_Avoid_: Order request, cart lookup

**Clarification**:
A reply asking the customer to narrow down a vague request, pick one item from a multi-item search, or split batches larger than 3 items without calling Swiggy.
_Avoid_: Fallback, error

**Blocked Write**:
An honest refusal for any request to place an order, pay, or modify account data (such as creating, editing, or deleting addresses) while those writes are disabled.
_Avoid_: Unsupported read, failed search

**Cart Lookup**:
A read-only Swiggy request to view the current Instamart cart and any verified bill amounts.
_Avoid_: Order preview, checkout, cart check command

**Unsupported Read**:
An honest reply for a read request Swiggy does not support or Grocer has not built yet, such as customer support chat, refunds, or deferred shortcuts.
_Avoid_: Blocked write, error

**Chat Help**:
A concise reply to greetings, thanks, or questions about what Grocer can do, without calling Swiggy.
_Avoid_: Fallback, small talk handler

**Grounded Reply**:
A shopping answer built strictly from current Swiggy data, never invented or rewritten by the language model.
_Avoid_: AI summary, generated price

**Cart Change**:
Adding or removing one or a few clear items in the Swiggy cart, verified by reading the cart before and after each change.
_Avoid_: Order, checkout, blind update

**Cart Clear**:
Emptying every item from the Swiggy cart, allowed only after the Telegram owner taps a fresh confirmation button.
_Avoid_: Reset, delete cart

**Uncertain Write**:
A cart change whose final state could not be confirmed with Swiggy, so it is never retried blindly or reported as done.
_Avoid_: Failed write, success with warning

**Active Address**:
The saved Swiggy delivery address chosen in memory for shopping lookups and cart updates, without changing Swiggy's account default or auto-clearing the cart.
_Avoid_: Default address, saved edit

**Order Lookup**:
A read-only Swiggy request to view recent past orders or delivery status for one selected order, fetched live and never stored or sent to the language model.
_Avoid_: Cached history, tracking alert

**Reorder Preview**:
A read-only stock and current-price check for items from a past order, with any cart addition happening only after a fresh button tap.
_Avoid_: Instant reorder, blind copy

**Checkout Review**:
A read-only summary showing the verified bill, delivery address, safe payment option, and confirmation button before any order can be placed.
_Avoid_: Draft order, instant buy

**Cart Fingerprint**:
A tamper-evident digest binding a Checkout Review to the exact items, quantities, prices, availability, total, address, payment option, and connection state.
_Avoid_: Cart ID, session hash

**Budget Cap**:
The maximum all-in amount including fees that Grocer allows for a single order (₹1,000 by default) without a chat override.
_Avoid_: Soft limit, subtotal limit

**Checkout Gate**:
The three required safeguards before placing an order: a valid button tap, a verified bill within the Budget Cap matching the Cart Fingerprint, and live checkout explicitly enabled.
_Avoid_: Flag check, prompt guard

**Uncertain Order**:
A checkout or payment attempt whose outcome could not be confirmed with Swiggy, so repeat orders are blocked until resolved.
_Avoid_: Failed order, retryable payment
