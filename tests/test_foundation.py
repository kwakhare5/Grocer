import os
import subprocess
import sys

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_reports_service_is_healthy() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_retained_website_is_reachable() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/")
        stylesheet = client.get("/assets/connect.css")
        script = client.get("/assets/connect.js")
        logo = client.get("/assets/logo-mark.svg")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Grocer" in response.text
    assert 'href="/assets/connect.css"' in response.text
    assert stylesheet.status_code == 200
    assert stylesheet.headers["content-type"].startswith("text/css")
    assert 'src="/assets/connect.js"' in response.text
    assert 'src="/assets/logo-mark.svg"' in response.text
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]
    assert logo.status_code == 200
    assert logo.headers["content-type"].startswith("image/svg+xml")


def test_unimplemented_connect_is_not_a_static_file_route() -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/connect/start", json={"phone_number": "+910000000000"})

    assert response.status_code == 404


def test_verifier_disables_ambient_intake_configuration() -> None:
    blocked = {
        "DATABASE_URL", "NEXT_PUBLIC_WHATSAPP_NUMBER", "SWIGGY_OAUTH_CLIENT_ID",
        "GROCER_TOKEN_KEY", "GROCER_DEDUPE_KEY", "GROCER_EFFECT_KEY",
        "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_PHONE_NUMBER_ID",
        "WHATSAPP_ACCESS_TOKEN",
    }
    environment = {key: value for key, value in os.environ.items() if key not in blocked}
    environment["GROCER_INTAKE_ENABLED"] = "true"
    result = subprocess.run(
        [sys.executable, ".agents/skills/verify-grocer/verify.py"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0


def test_default_app_import_does_not_enable_ambient_intake() -> None:
    environment = {"GROCER_INTAKE_ENABLED": "true"}
    for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP"):
        if key in os.environ:
            environment[key] = os.environ[key]
    result = subprocess.run(
        [sys.executable, "-c", "from app.main import app; print(len(app.routes))"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0


def test_configured_entrypoint_refuses_unverifiable_account_ownership() -> None:
    from unittest.mock import patch

    from app.main import configured_app

    with patch.dict(os.environ, {"GROCER_INTAKE_ENABLED": "true"}, clear=True):
        try:
            configured_app()
        except RuntimeError as error:
            assert "account ownership" in str(error)
        else:
            raise AssertionError("unsafe intake must not start")
