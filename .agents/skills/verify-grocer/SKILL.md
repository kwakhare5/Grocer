---
name: verify-grocer
description: Drive Grocer's landing, OAuth, signed WhatsApp shopping, account and checkout journeys; capture local proof and run separately authorized read-only qualification.
---

# Verify Grocer

Run from the repository root. Read the [feature map](features/README.md) before driving a feature. Do not use a hosted webhook or an account's contact details for local verification.

## Launch

The local driver launches the production FastAPI factory in-process with HTTPX ASGI, not a listening socket. Every case starts with a fresh PostgreSQL schema, loads the DDL from `db/`, and bootstraps only synthetic fixtures. No application migrations run. The same app handles the landing, the OAuth callback, the signed WhatsApp webhook and the authenticated worker request. External Meta, Groq and Swiggy requests are scripted at their HTTP boundaries.

Use Python 3.12 with `requirements-dev.txt` (`python -m pip install -r requirements-dev.txt` if needed). Use an existing disposable `grocer_connect_test` database on loopback or start an empty one, for example in PowerShell:

```powershell
$grocerContainer = docker run --rm -d -p 127.0.0.1::5432 -e POSTGRES_USER=grocer_test -e POSTGRES_PASSWORD=disposable-test-only -e POSTGRES_DB=grocer_connect_test postgres:17
$grocerPort = (docker port $grocerContainer 5432/tcp).Split(':')[-1]
$env:GROCER_CONNECT_TEST_DSN = "postgresql://grocer_test:disposable-test-only@127.0.0.1:${grocerPort}/grocer_connect_test"
$env:LIVE_CHECKOUT_ENABLED = 'false'
```

Use only the container ID returned by this run. Wait for Doctor to pass before driving; an allocated port is not readiness. Run one driver at a time per database. Schemas isolate rows, but the per-shopper advisory lock is database-wide. Give concurrent runs separate containers and loopback ports.

## Doctor

```powershell
python .agents/skills/verify-grocer/scripts/verify-local.py doctor
```

Require `Doctor OK`. This read-only check verifies the loopback DSN, authenticated connection, fixture schema privileges and checkout flag. The app itself starts fresh for each drive; the Connect recipe verifies landing and signatures. Rerun Doctor after an unexpected failure.

## Drive

```powershell
python .agents/skills/verify-grocer/scripts/verify-local.py drive all
```

Substitute a feature ID from the map for `all`. Use `drive g3` for the [focused single-pack edit and reply regressions](features/shopping.md), not in place of `drive all`. The harness makes the real ASGI HTTP calls. A WhatsApp proof starts with the Connect handoff, posts to `/api/whatsapp/webhook` with a synthetic Meta signature, then wakes `/internal/connect/process` with the test job credential. The worker reply is observed at the external Meta HTTP boundary. A confirmation test must send the interactive button ID rather than retyping its title. The helper also executes Doctor before every drive. Use `python -m pytest -q -p no:cacheprovider tests/` for the full gate and `python -m ruff check . .agents/skills/verify-grocer/scripts/` for lint.

## Evidence

The local driver prints the checkout SHA, UTC time, exact selected journeys, results and exit code. The raw UTF-8 transcript is retained under `.scratch/verification-proof/` even if the console escapes unsupported characters. An assertion failure is not a pass. Review both the reply and exact side effects in the named test: verify the outgoing payload and provider calls, no mutation on stale or replayed input, and successful effects visible on a fresh read. Never collect real message bodies, tokens, account identifiers or address details. Record the date, command and raw result in `STATUS.md`, distinguishing signed local, live model, read-only integrated worker and real WhatsApp delivery.

## Cleanup

Pytest closes both connection pools and drops each run-owned schema in fixture teardown. No application server needs stopping. If this run started the disposable database above, run `docker stop $grocerContainer` to remove only that container, even on a failed run. Leave a pre-existing database alone. Verify the proof file still exists after teardown.

## Read-only qualification

The local driver does not replace real-provider proof. Use these separate actions only when specifically authorized. Both require an approved Groq key and `LIVE_CHECKOUT_ENABLED=false`; `--model-only` does not use a database, Swiggy, or Meta.

```powershell
$env:PYTHONPATH = '.'
python .agents/skills/verify-grocer/scripts/verify-real-shared.py --model-only --fresh
python .agents/skills/verify-grocer/scripts/verify-real-shared.py --qualification --fresh
```

`--fresh` selects the second **bundled** corpus, not the sealed G3 holdout. Treat a bundled corpus as replay once any of its cases have been examined for tuning or run. Omit `--fresh` to replay the baseline, or use `--model-only --corrections` to replay the quantity-correction corpus. Using one corpus in both modes compares different proof boundaries; it is not two unseen holdouts.

The recorded G3-specific live worker replay and sealed model cases do not currently have a tracked driver command. Their existing transcripts are historical evidence, not a reproducible qualification recipe; do not present a bundled replay as a substitute. Keep the unused sealed cases unopened until qualification is authorized.

For the integrated worker, run Doctor on the disposable loopback DB. The runner also reads the designated preview service configuration from Render and looks up the unexpired authorized tester connection in a read-only preview database transaction; it won't refresh that connection. If any prerequisite is missing, record it and do not substitute a different account. The worker stages replies locally, without the signed webhook or Meta delivery. The runner refuses non-read Swiggy tools and compares cart fingerprints before and after. Set `GROCER_VERIFY_PICK_SAVED_ADDRESS=1` only if approved; it chooses an existing address in local test state, not on the Swiggy account. Keep credentials in environment variables or the existing untracked `.env`. Groq calls are paced at 35 seconds and the run stops on a rate limit.

The current runner is not a controlled one-call versus two-call comparison and does not record complete per-call token usage or cost. Do not use its existing output to claim that comparison passed. The approved qualification gate, thresholds and separate live-call authorization are in [SPEC.md](../../../SPEC.md#acceptance-and-cutover) and [BUILD-TICKETS.md](../../../BUILD-TICKETS.md#cleanup-and-ai-qualification-gate--approved-december-17-2026). Freeze case eligibility, digest, expected outcomes, scoring and call budget first. Measure each model call and the complete turn, including pacing, timeouts and incomplete cases; record provider usage and a dated price or mark cost unknown. Local safety tests supplement real Groq and read-only Swiggy evidence; neither is proof of real WhatsApp delivery.

Freeze fresh synthetic requests and expected outcomes before sending the first one. Keep unused sealed cases out of tuning. Score exact product, count, add versus set, negation, corrections, independent/conditional scope, misleading clarification, private egress, and latency. Do not count a parseable plan or generic clarification as success. If a case informed the fix, retain it as a regression and use unseen wording for the next qualification. The real worker checks only reads; the signed shopping proof checks the cart update, stale and replay protection, and the final verified bill. Record case failures, timeouts and blocked prerequisites separately; a signed pass, a replay pass, or a matching cart fingerprint alone does not qualify G3 for expansion.

## Maintain the map

Use the local library's `maintain-verification-skill`: compare each feature with the current routes and test, then drive every mapped feature after Doctor. Correct skill drift here. Record any actual product failure or unmet live prerequisites separately instead of weakening the mapped check.
