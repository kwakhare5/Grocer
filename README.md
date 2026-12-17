# Grocer

Grocer is being rebuilt as a WhatsApp shopping interface for Swiggy Instamart. The R1 backend serves the retained website and a health endpoint; Connect, shopping and checkout are not implemented.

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

- [Product requirements](PRD.md) describe the shopper experience.
- [Rebuild specification](SPEC.md) describes the architecture, safety rules and qualification targets.
- [Rebuild tickets](BUILD-TICKETS.md) define the order and proof for the new app.
- [Status](STATUS.md) records what has actually been done and tested.
- [Swiggy MCP reference](docs/swiggy-mcp/llms-full.txt) is the retained provider reference.

The intended integration destination is `main`. Integration, real-provider calls and deployment require separate approval.
