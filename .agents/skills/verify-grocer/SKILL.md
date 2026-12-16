---
name: verify-grocer
description: Create, run, and maintain Grocer verification cases for signed WhatsApp journeys, Groq shopping interpretation, and approved read-only Swiggy worker checks.
---

# Verify Grocer

Run from the Grocer repository root. Use the scope and evidence gates in `BUILD-TICKETS.md`; an available verifier does not authorize a live call.

## Create a verification case

- Choose the seam that proves the requirement: a signed webhook for the shopper journey, the Groq adapter for interpretation, or the integrated worker for live read-only replies and effects.
- Freeze synthetic wording and expected outcomes before the real-model run. Score the action, item, amount, relative vs. absolute quantity, negation, conditional scope, and source evidence where relevant. A successful HTTP response or a generic clarification is not an interpretation pass.
- Reuse `tests/test_connect_handoff.py` for signed requests and local ASGI clients. Script Meta, Groq, and Swiggy at their HTTP boundaries; never use real credentials or account data in fixtures. Verify both the reply and exact calls: one combined cart mutation and one verified final bill for an eligible list; no mutation on stale, unsafe, or replayed input.
- For privacy, inspect the outgoing model payload. Check that private text never reaches Groq and that ordinary shopping wording is not incorrectly held back.

## Run and maintain verification

- Set `LIVE_CHECKOUT_ENABLED=false` and use a disposable `grocer_connect_test` database on `127.0.0.1` via `GROCER_CONNECT_TEST_DSN`. Fixtures create isolated schemas using the DDL in `db/`.
- Run the signed cases with `python -m pytest -q -p no:cacheprovider tests/test_prose.py tests/test_shared_shopping.py`. Run `python -m pytest -q -p no:cacheprovider tests/` and `python -m ruff check .` for the full local gate.
- For an authorized real-model holdout only, set `$env:PYTHONPATH = '.'` in PowerShell and run `python .agents/skills/verify-grocer/scripts/verify-real-shared.py --model-only`. For the separately authorized Groq/Swiggy worker gate, use `--qualification` instead. The worker mode reads the approved preview connection, writes only to isolated loopback PostgreSQL, refuses non-read Swiggy tools, and does not send to Meta. Set `GROCER_VERIFY_PICK_SAVED_ADDRESS=1` only when choosing an existing address for local verification was authorized.
- Unlike testing a live edit, the worker gate checks model proposals, read calls and same-turn provider bills, privacy, dependent changes that do not write, plus an unchanged cart fingerprint. The signed local case proves the actual batch mutation. The runner paces Groq requests by 35 seconds and stops on a rate limit. Diagnostic overrides or replayed examples are comparison evidence, not qualification.
- Preserve failing inputs as regressions. Once a case informs a fix, add fresh synthetic cases of the same kind for requalification rather than changing their expected outcome. Record the date, command, and raw summary in `STATUS.md`. Label scripted tests, real-model holdouts, integrated read-only workers, and any separately authorized live WhatsApp checks distinctly.
