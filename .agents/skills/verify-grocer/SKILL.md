---
name: verify-grocer
description: Verify Grocer redesign journeys through signed WhatsApp webhooks, disposable PostgreSQL, and scripted provider HTTP responses.
---

# Verify Grocer

Work on local main in D:/Grocer. Use the current scope and evidence gates in BUILD-TICKETS.md.

- Run with GROCER_CONNECT_TEST_DSN pointing to a disposable PostgreSQL database named grocer_connect_test on 127.0.0.1. Fixtures create isolated schemas and use the local DDL under db/.
- Run python -m pytest -q -p no:cacheprovider tests/test_prose.py for signed text journeys and python -m pytest -q -p no:cacheprovider tests/ for the full local gate. Run python -m ruff check . for lint.
- Build signed requests and local ASGI clients using tests/test_connect_handoff.py. Use HTTP boundary fixtures for Meta, Groq, and Swiggy. Never use real credentials or account data in fixtures.
- Record the date, proof command and raw summary in STATUS.md. Distinguish scripted provider proof, authorized real-model holdout proof, and approved live WhatsApp proof. Keep checkout locked.

Watch the outward reply and exact provider calls or effects. For unsafe, stale, or replayed actions, test the absence of mutations as well as the shopper reply. For privacy cases, inspect the exact outbound model payload.
