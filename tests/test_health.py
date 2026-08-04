from fastapi.testclient import TestClient

from tamra.main import create_app


def test_healthz_reports_version_without_touching_dependencies() -> None:
    client = TestClient(create_app())

    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"]


def test_readyz_reports_the_database_check() -> None:
    client = TestClient(create_app())

    response = client.get("/readyz")

    assert response.status_code == 200
    body = response.json()
    assert "database" in body["checks"]
    assert isinstance(body["checks"], dict)
