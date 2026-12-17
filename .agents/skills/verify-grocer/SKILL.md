---
name: verify-grocer
description: Verify Grocer's local HTTP health and retained landing page; use when checking the R1 foundation.
---

# Verify Grocer

Run only with synthetic local state. The helper exercises the default unconfigured app; a configured synthetic Connect journey is covered separately by the integration test. Read `features/README.md` before driving. The helper never opens external links, uses a provider, or touches a database.

## Launch

From the repository root, install `requirements-dev.txt` in a local Python environment, then run `python .agents/skills/verify-grocer/verify.py`. It starts its own Uvicorn process on an ephemeral loopback port with access logging disabled. It requires no data, migrations, authentication, or seed. The helper stops only its own process, including on failure; do not drive another instance.

## Doctor

The helper checks its own process is alive, its startup log names the chosen port, and `GET /health` returns `{"status":"ok"}` before driving. Requests use a direct loopback connection without proxies or redirects. If it fails, inspect the retained `server.log`, and rerun the helper rather than attaching to an unknown process. A port could be claimed in the short interval after selection: a server startup failure is not a successful proof.

## Drive

The helper drives the landing-page feature over HTTP: `GET /` and its CSS, JS and logo assets. It also sends a bodyless local `POST /api/connect/start` and records the expected 404 for the unconfigured app. This is not a browser or working Connect flow test. For the configured synthetic journey see the Connect recipe. For browser journeys, start your own `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log` on a free port; confirm the process is alive, its startup log names that port, and `/health` returns `{"status":"ok"}`. Configure the browser to block all non-loopback requests before loading the page, and follow the feature recipes. Stop only that process after the session. Do not use a shared instance.

## Evidence

The helper prints a unique `grocer-evidence-*` directory in the system temporary directory; `result.txt`, `landing.html`, and `server.log` survive cleanup. Record actions and observed responses, and for future writes independently verify effects through user-facing boundaries. Never infer real provider behavior from local checks. Do not use real personal data.

## Cleanup

The helper terminates and waits for the process it started, even on failure; it never kills by name or removes evidence. Confirm the printed evidence directory and result file remain after the helper exits. Remove evidence only with separate authorization.

## Helpers

Invoke `python .agents/skills/verify-grocer/verify.py` from the repo root. The script uses only the Python standard library plus installed app dependencies.

For future changes, use the local `maintain-verification-skill` workflow to audit all feature files against source and drive each reachable feature.
