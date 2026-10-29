# 06: Honest Support handoff

**What to build:** Enable shoppers asking for refunds, cancellations, missing-item help, or order complaints to receive a clear, concise, honest reply pointing them to customer support inside the Swiggy app — without ever calling Swiggy's internal `report_error` tool or pretending Grocer can resolve order issues.

**Blocked by:** None (can start immediately).

**Status:** done (local synthetic proof; live check gated in Ticket 07)

- [x] **Interpretation** adds `support_handoff` (zero extra fields) for refunds, order cancellations, missing items, damaged goods, and order complaints (keeping checkout, payment, and address create/edit/delete strictly in `write_blocked`).
- [x] Handler makes zero Swiggy calls (never calls `report_error`) and replies clearly that Swiggy does not expose customer support tools, directing the user to the Swiggy app.
- [x] Synthetic tests (disposable PostgreSQL + boundary fakes) and targeted Ruff pass locally.
