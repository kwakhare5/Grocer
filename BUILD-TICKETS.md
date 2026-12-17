# Grocer rebuild tickets

The approved [specification](SPEC.md) and [product requirements](PRD.md) govern this work. The old application was removed in one cut; these are milestones for building one new application, not a plan to retain or delete the old app in slices.

| ID | Blocked by | Deliverable and proof |
|---|---|---|
| R1 | — | **New foundation:** create the minimal runnable app, local configuration and project-local verification skill, retaining the existing website. Prove launch, health, the website's reachable entry point, evidence retention and cleanup without live services. |
| R2 | R1 | **Connect and intake:** reconnect the retained website to the new backend; recreate the WhatsApp handoff, sender verification, OAuth, signed webhook, durable deduplication and ordered work. Verify a synthetic shopper can connect and repeated events do not repeat effects. |
| R3 | R2 | **Shopping:** recreate search, browsing, addresses, cart edits and complete bills using the one-model target. Verify exact effects, privacy, ambiguity, consent, price changes and replay locally. |
| R4 | R2 | **Orders and privacy:** recreate history, delivery, reorder, support, disconnect and deletion. Verify provider facts, no silent substitution and recovery-only access with local fixtures. |
| R5 | R3, R4 | **Checkout and recovery:** implement locked checkout and uncertain-payment recovery. Verify exact-tap approval, the cap, expiry, restart, duplicate, partial and uncertain outcomes with simulated providers. No live checkout. |
| R6 | R3, R4, R5 | **Complete verification:** use the library's creation and maintenance workflows to cover and drive every mapped feature. Record evidence, failures and unreachable prerequisites without weakening checks. |
| R7 | R6 | **Freeze AI qualification:** prepare unseen cases, expected effects, scoring, digest, one-call comparison, call budget and token, cost and latency accounting. Present prerequisites for separate live authorization. |
| R8 | R7 and separate live authorization | **Qualify and review:** run paced Groq and read-only Swiggy checks and report results against [SPEC.md](SPEC.md#verification-and-qualification). No real writes or Meta sends. Stop before release approval. |

Tests should exercise the signed WhatsApp webhook and website/Connect paths where practical, with disposable PostgreSQL and scripted external providers. These local checks do not prove real WhatsApp delivery or provider reliability.
