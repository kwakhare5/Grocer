# Checkout, deletion and recovery

Checkout needs the current WhatsApp confirmation for the exact bill. A user can delete their Grocer data, with minimum recovery state retained only while a payment remains uncertain.

## Sub-features

- `checkout-tap`: Show verified bill and require a real interactive tap; replay cannot start a second payment.
- `privacy-delete`: Disconnect immediately and retain only the minimum recovery access.
- `privacy-expire`: An authenticated idle wake removes expired context, not active payment protections.

## How to get to it (user POV)

Ask about checkout or request deletion in WhatsApp. Review the bill and provider-backed choices; a typed “yes” must not place an order. An unresolved checkout can still be checked, not repeated.

## Driving it with the signed HTTP harness

Preconditions: Doctor passes; the simulated checkout and recovery cases use synthetic carts and payments. Live checkout stays disabled.

- Run `python .agents/skills/verify-grocer/scripts/verify-local.py drive checkout-privacy`. One tap starts one simulated payment; replay and additional cart edits do not. Deletion refreshes an expired provider token before deciding if recovery access is needed. The authenticated idle wake scrubs expired data and preserves active write blocks.

## Gotchas

This harness cannot prove a real UPI payment or deployment scheduler. The signed scheduler fixture does not configure or contact hosted QStash.
