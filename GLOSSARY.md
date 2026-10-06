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
A reply asking the customer to narrow down a vague request or pick one item from a multi-item message without calling Swiggy.
_Avoid_: Fallback, error

**Blocked Write**:
An honest refusal for any request to change the cart, place an order, or modify account data while writes are disabled.
_Avoid_: Unsupported read, failed search

**Cart Lookup**:
A read-only Swiggy request to view the current Instamart cart and any verified bill amounts.
_Avoid_: Order preview, checkout, cart check command

**Unsupported Read**:
An honest reply for a read request not yet built, such as order history, delivery tracking, or support.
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
