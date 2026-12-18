# Grocer rebuild specification

## Goal

Rebuild Grocer as one application that lets a shopper use Swiggy Instamart through WhatsApp. The website starts account connection; the shopper searches, manages a cart and addresses, checks orders, and eventually approves checkout in chat. [PRD.md](PRD.md) defines the shopper experience.

The old backend, tests and verifier were removed in one cut. The existing `web/` website is retained for reuse; its old backend-dependent behavior must be reconnected and verified against the new application. Build a new backend rather than maintaining an old route beside it. Shopping is unavailable until the replacement exists. The intended integration destination is `main`; integration requires separate approval.

## Delivery approach

Karan approved thin end-to-end milestones on December 18, 2026. First prove a real Groq response and a read-only Swiggy MCP call, then build a simple local product-search chat and bring it to WhatsApp early. Expand to cart, addresses, orders, privacy and locked checkout in small demonstrated stages; see [BUILD-TICKETS.md](BUILD-TICKETS.md). Build for Karan's account first, with multi-user onboarding and privacy required before invitations.

Demonstrate each milestone through the real application and real providers where applicable, alongside synthetic safety and failure tests. Report real and simulated proof separately. Review existing work for reuse, but do not treat synthetic-only components as a working real journey. Real account writes, Meta sends, deployment, invitations and live checkout require separate approval.

Karan approved the current connection-only step: the Vercel website opens Swiggy sign-in directly, the existing free Render backend handles the secure callback and WhatsApp webhook, and one test reply to Karan's own number confirms message delivery. Reuse the encrypted connection when possible; show clear failures and retry. Verify callback logging and prevent authorization codes entering logs before activation. No shopping behavior is included in this step. The later shopping milestones remain in scope.

## Simple shopping path

For an ordinary shopping message, aim for **one Groq model and one interpretation**. The model proposes what the shopper wants; Python checks privacy, intent, exact item and quantity, permissions, conditions, consent and current Swiggy state. Only Python can request a permitted effect. The reply reports verified results, never a model's claim that a change happened.

One call is the preferred design, not a proven guarantee. Measure its accuracy, privacy, latency and cost against a suitable baseline before accepting it. Do not remove safety checks or introduce another model, hidden retry or keyword router merely to reach the target.

## Product requirements

- Connect through the website and WhatsApp, verify the sender, and link the shopper's own Swiggy account through OAuth. Resume a still-current request after connection.
- Search and browse products; select or manage addresses; add, change and remove specific packs; and show a complete verified bill. Apply a clear specific-pack edit without an extra tap only after validating its full effect. Ask when the pack or quantity is unclear.
- Combine compatible cart changes in one update. Require fresh consent if a quoted price rises and a current WhatsApp button tap to clear the whole cart. Keep independent requests separate from unresolved or dependent ones.
- Show order history and delivery status; preview reorder against current prices and stock without silent substitution; provide support and privacy controls.
- Require a current physical WhatsApp tap tied to the exact cart, address, payment option and total before checkout. Enforce the ₹1,000 cap including fees. Keep checkout locked during development. An uncertain payment blocks further cart and money writes until reconciled.

## Safety and architecture

Use one FastAPI application, a PostgreSQL-backed queue and state store, and the existing free-tier Groq model. Swiggy is the authority for stock, prices, cart, bill and payment or order status. Verify webhook signatures, deduplicate messages, process each shopper's work in order, and record durable claims before provider writes. Never blindly retry an uncertain effect.

Keep private addresses, contact details, provider IDs, tokens and private history out of Groq. Encrypt stored credentials, keep secrets out of logs and source control, and minimize temporary shopper context within 24 hours. Preserve only encrypted recovery access when needed to resolve an uncertain payment, then remove it.

The previously applied migrations `001`–`010` are retained unchanged as history. The rebuild must not alter a real database, customer account, hosted service or migration ledger without separate authorization. Git history is retained; the old implementation is available there for reference, not as a second application route.

## Verification and qualification

Recreate the project-local verification skill using the library's `create-verification-skill` and `maintain-verification-skill` workflows. It must launch and check the new app, drive each mapped user-facing feature, capture evidence, and clean up only resources started by the run. Verify behavior through real app boundaries with disposable local state and scripted external provider responses. A local pass is not proof of real Groq, Swiggy or WhatsApp behavior.

Before pre-launch AI qualification, freeze the synthetic case mix, expected outcomes, scoring, corpus digest, call budget and prerequisites. The target is at least 100 unseen cases, at least 95% correct overall with category results, zero observed wrong or duplicate writes and private-data leaks, and model-call p95 below eight seconds. This is not a prerequisite for the first real-provider smoke test or local demo. Report per-call and end-to-end latency, timeouts, provider-reported tokens and applicable dated pricing; mark missing usage or cost unknown.

Karan authorizes real Groq and read-only Swiggy MCP calls for this project. Use only the existing free tiers, respect provider pacing and `Retry-After`, and stop if quota or cost is uncertain. Swiggy qualification is read-only, with cart fingerprints before and after. Real Meta sends, provider writes, deployment, invitations and live checkout require separate approval; Karan places the first real order.
