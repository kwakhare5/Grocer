# Handoff

- A fresh local, no-action Meta webhook is in `app/main.py`; synthetic checks and limitations are recorded in `STATUS.md`. FastAPI and Uvicorn and deployment to Render were approved; it is not yet deployed or connected. Pushing still needs separate approval.
- Follow `phases/01-first-journey.md` in order; later phase plans are drafts to grill and approve. Record current evidence in `STATUS.md`, separate from the historical evidence there.
- Keep existing Neon data, migration ledger, credentials, hosting configuration and historic tags untouched. Old SQL remains in Git history. Verify the registered callback, hosted logging and Meta test setup before relying on them.
- Ask separately before dependencies, schema changes, pilot data changes, hosted changes, real Meta sends, paid calls, account writes or deployment. Keep live checkout disabled.
