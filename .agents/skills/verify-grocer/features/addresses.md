# Manage saved delivery addresses

The shopper can select a saved delivery address, add one privately, and confirm deletion of a particular address.

## Sub-features

- `addresses-select`: Use a saved address for the shop.
- `addresses-add`: Collect address fields locally and confirm the exact draft.
- `addresses-delete`: Reject an old confirmation after cancellation or reconnect.

## How to get to it (user POV)

From the connected chat, ask to use a saved address or ask to add or remove one. Use the exact confirmation button for a change.

## Driving it with the signed HTTP harness

Preconditions: Doctor passes; synthetic address tools return named saved addresses and the cases opt into local-only address writes.

- Run `python .agents/skills/verify-grocer/scripts/verify-local.py drive addresses`. The selected address is used for the exact pack. Address collection does not go to Groq, and the worker calls create only for the confirmed draft. Old deletion buttons do not apply after cancellation or reconnect.

## Gotchas

Never drive this recipe with real addresses or a live provider token. Local address-write permissions do not enable hosted address writes.
