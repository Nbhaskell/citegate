from fastapi.testclient import TestClient

from citegate import __version__
from citegate.api.app import HOST, PORT, create_app
from citegate.config import Settings


def client(**env: str) -> TestClient:
    settings = Settings(_env_file=None, **env)  # type: ignore[arg-type]
    return TestClient(create_app(settings))


def test_status_reports_settings_and_unbuilt_parts_as_null() -> None:
    response = client().get("/api/status")
    assert response.status_code == 200
    assert response.json() == {
        "service": "citegate",
        "version": __version__,
        "allow_hosted": False,
        "synthetic_data": True,
        "providers": None,
        "database": None,
        "tracing": "off",
        "spend_usd_today": None,
    }


def test_status_shows_the_hosted_switch() -> None:
    assert client(CITEGATE_ALLOW_HOSTED="true").get("/api/status").json()["allow_hosted"] is True


def test_api_binds_to_localhost_on_the_documented_port() -> None:
    assert HOST == "127.0.0.1"
    assert PORT == 8500


def test_status_is_in_the_openapi_schema() -> None:
    schema = client().get("/openapi.json").json()
    assert "/api/status" in schema["paths"]
