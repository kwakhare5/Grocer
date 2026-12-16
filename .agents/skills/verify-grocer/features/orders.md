# Order history, delivery, reorder and support

The shopper can see prior orders and the current delivery status, review a reorder, or ask Grocer to draft a support report for them.

## Sub-features

- `orders-history`: Show confirmed items without provider order identifiers.
- `orders-delivery`: Show the best verified status and ETA.
- `orders-repeat`: Verify exact packs, skip unavailable ones and preserve unrelated cart lines.
- `orders-help`: Draft a report without submitting it.

## How to get to it (user POV)

Ask for the previous order, current delivery, a repeat, or help in a connected WhatsApp chat. Confirm a reorder only after checking its preview. Copy a support draft to Swiggy yourself.

## Driving it with the signed HTTP harness

Preconditions: Doctor passes; the order and reorder fixtures seed synthetic history and current offers.

- Run `python .agents/skills/verify-grocer/scripts/verify-local.py drive orders`. Look for returned item/status/ETA without raw provider references. Reorder only verified packs with one exact write on confirmation. The help case returns a draft with no provider call.

## Gotchas

A live account with no prior order cannot prove exact reorder. Do not replace that prerequisite with Go To Items and count it as a real reorder.
