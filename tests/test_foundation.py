from fastapi.testclient import TestClient

from app.main import app


def test_health_reports_service_is_healthy() -> None:
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_retained_website_is_reachable() -> None:
    with TestClient(app) as client:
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
    with TestClient(app) as client:
        response = client.post("/api/connect/start", json={"phone_number": "+910000000000"})

    assert response.status_code == 404
