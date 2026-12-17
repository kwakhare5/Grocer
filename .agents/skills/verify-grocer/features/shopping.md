# Find products, change the cart and read the bill

A shopper can request catalog results and the full bill together, or confirm an exact change and get the verified final bill.

## Sub-features

- `shopping-reads`: Search and show the current bill together, then browse more results from that same search.
- `shopping-direct`: With isolated writes, add an accepted catalog pack, set a named quantity or remove an exact pack without a tap; read back the actual bill.
- `shopping-batch`: Confirm one update for multiple exact packs.
- `shopping-uncertain`: Reject stale context, unclear counts and conflicting scopes without a write.
- `shopping-recovery`: A signed cart request reconciles an interrupted reorder claim without replaying the update.

## How to get to it (user POV)

Connect in WhatsApp and select a saved address. Ask for a product and what you owe. Request a cart change; if there is a current confirmation, tap it to apply the shown change.

## Driving it with the signed HTTP harness

Preconditions: Doctor passes; the shopping fixture supplies a confirmed saved address and exact catalog/cart packs.

- Run `python .agents/skills/verify-grocer/scripts/verify-local.py drive shopping`. Check the normal signed catalog entry point and its exact pack selection. Confirm one compact typed mixed read produces the exact provider search and a same-turn bill. A browse follow-up must use the same catalog without a new search. Check that a failed catalog lookup does not suppress an independent bill, and that private details do not reach providers. A verified single-pack edit writes once without a tap; conflicting packs and stale receipts cannot authorize it, and higher quotes require a current tap. A two-item quantity change must have no write until the tap, then one provider update with exact pack IDs and quantities and one reconciled final bill. Negated, stale and unclear edits must not write.
- For G3 alone, run `python .agents/skills/verify-grocer/scripts/verify-local.py drive g3`. Check an exact previously shown pack add, clear quantity change and specific-pack removal against the provider mutation and final bill. A correction applies only the final effect, a replay never writes again, and a stale or ambiguous reference cannot bind to a different pack. An ungrounded quantity question needs focused clarification, while an explicit cart question still returns the verified bill; neither may offer or apply a cart edit.

## Gotchas

The scripted model can intentionally return a misleading plan; the case must check Python's decision, not only that Groq parsed. The verifier exercises both default app routing and cases that explicitly select the shared lane; fixed provider responses are not live provider proof. Real-provider verification is read-only and cannot prove a real cart write.
