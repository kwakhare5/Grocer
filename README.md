# Grocer

Grocer is being rebuilt as a WhatsApp shopping interface for Swiggy Instamart. The existing website in `web/` is retained for reuse. The old backend, tests and verifier have been removed; **there is no runnable replacement backend yet**, so website connection flows are not currently verified.

- [Product requirements](PRD.md) describe the shopper experience.
- [Rebuild specification](SPEC.md) describes the architecture, safety rules and qualification targets.
- [Rebuild tickets](BUILD-TICKETS.md) define the order and proof for the new app.
- [Status](STATUS.md) records what has actually been done and tested.
- [Swiggy MCP reference](docs/swiggy-mcp/llms-full.txt) is the retained provider reference.

The integration branch is `grocer-cleanup-ai-proof`. Worktree branches merge into it, not `main`. New setup and verification commands will be documented when the foundation exists. Real-provider calls and deployment require separate approval.
