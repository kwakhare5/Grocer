# Phase 2: Natural conversation

**Draft: grill and approve this phase before building.** Depends on the first real journey.

## Ordered checklist

- [ ] **Scope and evaluation:** Agree supported read-only requests, representative holdout examples and pass criteria, including questions that must not become writes. Local proof: cases distinguish asking about quantity from changing it.
- [ ] **Interpret one request:** Send a synthetic shopping request to the Groq adapter and receive a structured interpretation. Local proof: valid interpretation and provider failure produce distinct outcomes; no action is invoked by the model.
- [ ] **Validate and ground:** Validate the result in Python against allowed read capabilities and real search data. Local proof: invalid, ambiguous and write-like outputs cannot reach a write path; ask for clarification where needed.
- [ ] **Respond through the journey:** Connect the validated read to the existing search and format a truthful answer. Local proof: supported, unsupported and failed requests have honest responses.
- [ ] **Online slice:** After required deployment and messaging approvals, prove one everyday request end to end. Record live versus synthetic results and evaluation costs separately.

## Open for grilling

Decide intent coverage, context, examples, thresholds, privacy, fallback and evaluation budget. Use Groq only; never send phone numbers, addresses, credentials or order history to the model. Authorized live evaluations are free-tier only and at least 25 seconds apart.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
