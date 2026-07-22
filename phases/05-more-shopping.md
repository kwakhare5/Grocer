# Phase 5: More shopping

**Draft: grill and approve each flow before building it.** Depends on earlier applicable phases.

## Ordered checklist

- [ ] **Capability map:** Check documented Swiggy tools and limitations; decide the order with Karan. Unavailable capabilities get an honest unsupported response.
- [ ] **Multiple items:** Start with two clear items, handle each result and ambiguity, and show the verified cart. Local proof: partial failure does not claim both succeeded. Ask before real writes.
- [ ] **Addresses:** Start with listing or selecting an address where supported. Local proof: ambiguity and missing addresses are handled; avoid sending addresses to the model. Ask before account changes.
- [ ] **Order history:** Start with one read-only recent order where supported. Local proof: empty and failed reads differ; avoid retaining snapshots beyond 24 hours.
- [ ] **Tracking:** Start with a read-only status for one selected order. Local proof: absent or unavailable status is not invented.
- [ ] **Reorders:** Start by resolving one past order without writing. Only after separate approval implement and prove a real cart change; report unavailable products.
- [ ] **Support:** Start with the smallest supported read or handoff. Local proof: unsupported or failed requests are explicit; approve account actions separately.
- [ ] **Online slices:** For each selected flow, run relevant local checks first, then prove the smallest real journey after required approvals; record evidence.

## Open for grilling

Feature order, provider capabilities, selection, privacy, mixed requests and recovery remain undecided. Do not build all flows ahead of their ticket.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
