import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[3]
evidence = Path(tempfile.mkdtemp(prefix="grocer-evidence-"))
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]

base = f"http://127.0.0.1:{port}"
command = [
    sys.executable, "-m", "uvicorn", "app.main:app",
    "--host", "127.0.0.1", "--port", str(port), "--no-access-log",
]
environment = {
    key: value
    for key, value in os.environ.items()
    if not key.upper().startswith("UVICORN_") and key.upper() != "WEB_CONCURRENCY"
}
environment["GROCER_INTAKE_ENABLED"] = "false"


def get(path: str, timeout: float = 5, method: str = "GET") -> tuple[int, str, bytes]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type", ""), response.read()
    finally:
        connection.close()


process = None
try:
    with (evidence / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            command, cwd=root, stdout=log, stderr=subprocess.STDOUT, env=environment
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError("server exited before readiness; inspect server.log")
            if f"Uvicorn running on {base}" not in (evidence / "server.log").read_text(
                encoding="utf-8"
            ):
                time.sleep(min(0.1, max(0, deadline - time.monotonic())))
                continue
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                status, _, health = get("/health", timeout=remaining)
                if status == 200 and json.loads(health) == {"status": "ok"}:
                    break
            except (OSError, ValueError):
                pass
            time.sleep(min(0.1, max(0, deadline - time.monotonic())))
        if time.monotonic() >= deadline:
            raise RuntimeError("server did not become ready")

        if process.poll() is not None:
            raise RuntimeError("server exited during doctor")
        print(f"doctor: started process {process.pid}; GET /health {health.decode()}")
        status, content_type, page = get("/")
        (evidence / "landing.html").write_bytes(page)
        css_status, css_type, _ = get("/assets/connect.css")
        js_status, js_type, _ = get("/assets/connect.js")
        logo_status, logo_type, _ = get("/assets/logo-mark.svg")
        connect_status, _, _ = get("/api/connect/start", method="POST")
        (evidence / "result.txt").write_text(
            f"doctor GET /health: {health.decode()}\n"
            f"drive GET /: {status}, {content_type}\n"
            f"drive GET /assets/connect.css: {css_status}, {css_type}\n"
            f"drive GET /assets/connect.js: {js_status}, {js_type}\n"
            f"drive GET /assets/logo-mark.svg: {logo_status}, {logo_type}\n"
            f"drive POST /api/connect/start (no data): {connect_status}\n",
            encoding="utf-8",
        )
        if (
            status != 200
            or not content_type.startswith("text/html")
            or b"Grocer" not in page
            or b'href="/assets/connect.css"' not in page
            or css_status != 200
            or not css_type.startswith("text/css")
            or b'src="/assets/connect.js"' not in page
            or b'src="/assets/logo-mark.svg"' not in page
            or js_status != 200
            or "javascript" not in js_type
            or logo_status != 200
            or not logo_type.startswith("image/svg+xml")
            or connect_status != 404
        ):
            raise RuntimeError("landing page or stylesheet did not meet the feature contract")
        print(
            f"drive: GET / {status}; CSS {css_status}; JS {js_status}; logo {logo_status}"
        )
        print(f"connect: POST /api/connect/start {connect_status} (unconfigured)")
except Exception as error:
    (evidence / "failure.txt").write_text(f"{type(error).__name__}: {error}\n", encoding="utf-8")
    raise
finally:
    if process is not None and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    print(f"cleanup: owned server stopped; evidence: {evidence}")
