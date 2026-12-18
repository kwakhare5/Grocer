# Grocer milestones

Karan approved this end-to-end sequence on December 18, 2026. R1 is complete; existing synthetic Connect/intake work remains in progress and must be reviewed for reuse.

## Current connection milestone

Karan approved this connection-only step on December 18, 2026:

- For Karan's account first, make the Vercel website's Connect button open Swiggy sign-in directly; save credentials securely and show an honest success or retry message.
- Keep the website on Vercel and use the existing free Render backend for the callback and WhatsApp. Verify the callback redirect and prevent authorization-code logging before activation.
- Reuse the existing encrypted Swiggy connection for testing when available. Point the Meta webhook to the verified backend and send one approved test reply to Karan's own WhatsApp number: “Grocer is connected.” Do not trigger shopping or cart actions.
- Verify Groq, Neon, Swiggy and WhatsApp separately with real evidence, alongside synthetic safety tests. Stay on free tiers; stop if cost or an extra permission is uncertain. Keep checkout locked.
- Review old files and services after the connection works; propose specific cleanup before deleting anything.

This is a prerequisite to the shopping milestones below, not a replacement for the real product. Build no shopping features during the connection-only step.

| ID | Depends on | Deliverable and proof |
|---|---|---|
| M0 | R1 | **Real provider smoke tests:** prove a real Groq response and a read-only Swiggy MCP call using the permitted free tier. Record exact results and prerequisites. No account writes. |
| M1 | M0 and connection milestone | **Local search:** a simple local chat accepts a product request, uses Groq and real Swiggy data, and shows a verified product name, pack and price with more options. Use the verified OAuth connection. |
| M2 | M1 | **WhatsApp search:** take the same search journey through real WhatsApp, including signed intake, duplicate handling and a separately approved real message to Karan. |
| M3 | M2 | **Read-only cart and bill:** show the real cart and available verified bill details; explain missing information. |
| M4 | M3 | **Cart edits:** add, change or remove a specific pack, verifying effects and prices. First real account change requires separate approval; ask on ambiguity or price increases, and require a physical button tap to clear the cart. |
| M5 | M4 | **Addresses and richer shopping:** handle default or chosen addresses, lists, typos and follow-ups; ask rather than guess. Account writes require separate approval. |
| M6 | M5 | **Orders, reorder and support:** show history and tracking, preview reorder against current stock and prices without silent substitutions, and provide honest supported actions. |
| M7 | M2 | **Multi-user connect and privacy:** link each shopper's own account, implement disconnect and deletion, and enforce 24-hour minimization before inviting users. |
| M8 | M4, M5, M6, M7 | **Locked checkout and recovery:** verify complete bills, exact physical-tap approval, the ₹1,000 cap, expiry and uncertain-payment recovery with simulated payments. Keep live checkout disabled. |
| M9 | M6, M7, M8 | **Launch qualification:** prove new-shopper and returning-shopper journeys, duplicates and failures; evaluate frozen unseen AI cases and report accuracy, privacy, latency and costs. Deployment, invitations and a first real order each require separate approval. |

Record dated raw proof in [STATUS.md](STATUS.md), distinguishing real-provider results from synthetic checks. Stop on unclear cost or exhausted quota. Do not claim unintegrated or synthetic-only work is live proof.
