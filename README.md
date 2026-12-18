# Grocer

Grocer is being rebuilt as a WhatsApp shopping interface for Swiggy Instamart. The default backend serves the retained website and a health endpoint. A configured Connect and intake path has synthetic tests but is not ready for real traffic; shopping and checkout are not implemented.

## Local setup

Use Python 3.12 or newer and a virtual environment. From the repository root:

```text
python -m venv .venv
```

Activate it (`.venv\Scripts\activate` on Windows or `source .venv/bin/activate` on Unix), then:

```text
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Open `http://127.0.0.1:8000/` or check `/health`. Stop the server with Ctrl+C. The retained page contains external links and fonts and an unavailable Connect form; loading it in a browser can contact those external font hosts. Local HTTP verification below does not.

```text
python -m pytest tests/
python -m ruff check .
python .agents/skills/verify-grocer/verify.py
```

The verification helper starts and stops its own loopback server and leaves evidence in the printed temporary directory. See `.agents/skills/verify-grocer/SKILL.md` for the feature map and limitations. No database or provider credentials are needed.

The synthetic Connect integration tests require a newly created disposable PostgreSQL container labeled `grocer.synthetic-test=true`, with no host mounts and a loopback-only published port. Set `GROCER_TEST_CONTAINER` to its container ID, and use separately named `queue_test`, `connect_test`, `worker_test`, and `journey_test` databases via `TEST_DATABASE_URL`, `CONNECT_TEST_DATABASE_URL`, `WORKER_TEST_DATABASE_URL`, and `JOURNEY_TEST_DATABASE_URL` respectively. The shared test guard checks the container and exact loopback URLs before any test runs; the tests apply only migrations 011–013. Do not point them at an existing database. The default `app.main:app` never enables intake from ambient settings; `app.configured:app` refuses to enable it pending a production safety review and a real confirmation-send adapter. The injectable app factory is for synthetic testing only. Do not expose this build to real traffic. Request-target logging at Uvicorn and all proxies must be disabled before any future OAuth deployment because OAuth and webhook-verification query strings contain secrets.

- [Product requirements](PRD.md) describe the shopper experience.
- [Rebuild specification](SPEC.md) describes the architecture, safety rules and qualification targets.
- [Rebuild tickets](BUILD-TICKETS.md) define the order and proof for the new app.
- [Status](STATUS.md) records what has actually been done and tested.
- [Swiggy MCP reference](docs/swiggy-mcp/llms-full.txt) is the retained provider reference.

The current milestone is hosted Swiggy sign-in and a WhatsApp connectivity reply to Karan's own number; shopping follows after those connections work. See [BUILD-TICKETS.md](BUILD-TICKETS.md). Karan approved the connection-only deployment and one test reply to his number. Other real account writes, Meta sends, invitations and checkout require separate approval.
