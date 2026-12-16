# Grocer backend architecture

This is the approved target. See [status](STATUS.md) for what the current preview actually does, the [specification](TECHNICAL-SPEC.md) for invariants, and [tickets](BUILD-TICKETS.md) for migration order.

```mermaid
flowchart LR
    Shopper <--> WA[WhatsApp]
    Shopper --> Landing[Connect landing]
    Landing --> App[FastAPI backend]
    WA <--> App
    App <--> PG[(PostgreSQL state and jobs)]
    App --> Groq[Groq interpretation]
    App <--> Swiggy[Instamart and UPI]
    Wake[Scheduled wake] --> App
```

| Module | Interface and ownership |
|---|---|
| Transport and account linking | Signed WhatsApp events, specific button taps, Connect ownership and OAuth. Accept work durably and verify tokens and replay. |
| State and work | Inbox, outbound results, references, claims, expiry, and reconciliation. A scheduled request wakes due work. |
| Conversation | Send privacy-filtered context and return strict, untrusted proposals. Never call Swiggy or grant authority. |
| Shopping and account actions | Resolve current targets, check conditions and consent, apply exact effects, and produce receipts. Swiggy owns authoritative state. |
| Checkout and orders | Exact bill approvals, one attempt, uncertain payment and partial-store reconciliation, history and verified on-demand tracking. |
| Privacy and support | Data expiry, account disconnect and deletion, and shopper-reviewed support reports. |

The replacement starts from the signed webhook and existing safety seams. Candidate reuse includes [app wiring](grocer_backend/app.py), [cart validation](grocer_backend/cart.py), [product binding](grocer_backend/product_binding.py), [checkout approval](grocer_backend/checkout_approval.py), and [scheduled recovery](grocer_backend/scheduled_recovery.py). The current worker has phrase-based routes. Implementation replaces them by capability after signed journey parity. Existing preview configuration and its previously applied SQL are required for rollback and historical proof until cutover.
