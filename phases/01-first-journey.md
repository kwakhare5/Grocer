# Phase 1: First real product reply

## Agreed outcome

Karan opens a fresh website, signs in to Swiggy, confirms the connection from his personal WhatsApp, sends a grocery search and receives one real available product with name, pack size and current price. The pilot accepts only his chosen sender. No AI, cart changes or checkout.

## Ordered modules and proof

- [ ] **Verify callback:** Find the selected registered Swiggy callback and verify the hosted logging boundary before enabling hosted sign-in; document unresolved facts.
- [ ] **Verify messaging feasibility:** Check Meta's test number, allowed recipient, interactive button, webhook access and costs. Stop if cost or free-tier eligibility is uncertain.
- [ ] **Verify cleanup route:** Identify a free scheduled cleanup option and its trigger trust boundary; estimate database and scheduler usage. Do not deploy it or touch pilot data without approval.
- [ ] **Local health:** Start a fresh backend and show a successful local health response.
- [ ] **Local website:** Display a simple sign-in entry with loading and error states, served locally; do not publish it.
- [ ] **Start OAuth:** Generate a state and PKCE-bound sign-in request; reject missing, incorrect or expired state locally.
- [ ] **Receive OAuth callback:** Exchange one valid callback, reject replay and failures, and keep credentials out of logs. Prove locally with authorized real read-only Swiggy.
- [ ] **Prove pending cleanup locally:** Before retaining real pending credentials, use disposable PostgreSQL to prove expired records are removed without new traffic, unexpired records are preserved, and unauthorized triggers fail. Hosted retention requires a verified deployed schedule and its own approval.
- [ ] **Hold pending credentials:** Encrypt and store one pending connection in disposable PostgreSQL with a 10-minute expiry. Reject expired records and test encryption and failure paths; do not retain real credentials until cleanup is proven for that environment.
- [ ] **Create handoff:** Show a link to Grocer's business or test number with a pending reference; Karan's personal number is the allowed sender, not the destination. Test expiry and keep publication behind approval.
- [ ] **Receive webhook:** Accept one verified inbound event locally, reject invalid signatures and handle duplicate deliveries; do not send real messages without approval.
- [ ] **Restrict sender:** Reject messages from senders other than Karan's chosen pilot number; do not log the number.
- [ ] **Send confirmation:** After a valid handoff from the allowed sender, send a confirmation button tied to the current pending connection. Test send failures and uncertain outcomes without blindly retrying. Real Meta sends need separate approval.
- [ ] **Confirm link:** Process one valid physical button tap and persist the connection; reject wrong-sender, expired and replayed taps.
- [ ] **Preserve reconnect:** Prove an abandoned or failed reconnect leaves the existing connection intact.
- [ ] **Select address:** Read the default or only saved address. If ambiguous, offer the available addresses in WhatsApp, accept only a current valid choice and continue the pending search; handle no addresses, expired choices and provider failures without invention. Confirm the available WhatsApp choice format and Swiggy address fields before choosing the interface.
- [ ] **Search one product:** Return one real available matching item with name, pack and price; report no result and provider failure distinctly. Use authorized read-only live data early.
- [ ] **Refresh credentials:** Refresh on expiry or 401 if supported; if refresh fails, ask to sign in again without leaking secrets.
- [ ] **Disconnect:** Ask for confirmation and remove only the selected connection after approval for real data deletion; verify isolation with disposable data.
- [ ] **Qualify hosted cleanup:** With separate hosted-change approval, verify scheduler authorization, actual execution and retention in the target environment before storing real pending credentials there. Prove temporary addresses and order snapshots are removed within 24 hours if stored.
- [ ] **Prove online:** After separate hosting and real-message approvals, complete sign-in, confirmation and one real product reply; record redacted real and synthetic results separately in STATUS.md.

## Constraints and gates

- Reuse suitable existing accounts, not the removed website or backend implementation; do not modify existing Neon data or migration history.
- Use a disposable local PostgreSQL database for tests. Ask separately before schema changes, dependencies, pilot data changes, deployment, real Meta sends, paid calls or account writes.
- Authorized real read-only Swiggy calls may be used early; synthetic checks still cover failure, expiry, replay and recovery. Pace live evaluations at least 25 seconds apart and stop if cost or quota is uncertain.
- Karan permits his number in the pilot website's WhatsApp link; do not publish without separate approval. Do not place orders; LIVE_CHECKOUT_ENABLED stays false.

## Open technical facts

Public documentation checked 2026-12-21:

- Meta documents [Cloud API business numbers](https://developers.facebook.com/docs/graph-api/reference/whats-app-business-account-to-number-current-status/register/) and [interactive reply buttons](https://developers.facebook.com/docs/whatsapp/guides/interactive-messages); this does not establish eligibility, delivery or cost for this account. Test-number availability and supported handoff, recipients, buttons and current message pricing remain to be verified in Meta's current setup.
- [Neon documents scheduled function triggers](https://neon.com/faqs) and [free-plan function allowances](https://neon.com/docs/introduction/plans). Actual project eligibility, schedule behavior, trigger authorization, database compute use and cost remain unverified; this is a candidate, not an approved service change.
- [Render documents runtime and request logs](https://render.com/docs/logging); this does not establish whether the actual callback URL or query is recorded anywhere in the selected hosting path. The registered Swiggy callback and the full hosting logging boundary remain unverified.

Do not mark provider gates done based on public documentation alone. No account settings, live sends, new services or schema changes are authorized by this research.

## Online checkpoints

- **Shell:** After deployment approval, verify the hosted website and backend health without sign-in or credentials.
- **Connection and messaging:** After hosted logging, cleanup, schema, hosting and real-message gates are satisfied and separately approved, prove sign-in and the confirmation tap before product search.
- **Product journey:** After the earlier checkpoint, prove an actual address selection if needed and one real product reply. Record redacted live and synthetic evidence separately. Do not call a partial checkpoint a completed phase.

## Working rule

Complete checks in order, one module at a time. Prove locally first, including failures; take a useful slice online only after the required approvals. Record dated commands and redacted real versus synthetic results in STATUS.md. Do not mark a box done without proof.
