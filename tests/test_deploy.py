"""Pieces the cloud deployment needs (Phase 6): the tunnel token, the caller's address behind
Cloud Run, and the dashboard served from the same image."""

import json
from pathlib import Path
from typing import Any

import anyio
import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.requests import Request

from citegate.api.admin import client_address
from citegate.api.app import create_app
from citegate.api.schemas import ChatRequest
from citegate.config import Settings
from citegate.providers.fake import FakeProvider
from citegate.providers.ollama import OllamaProvider


def settings(**env: Any) -> Settings:
    return Settings(_env_file=None, **env)


def test_the_access_token_is_sent_on_every_ollama_call() -> None:
    seen: list[httpx2.Headers] = []

    def handler(r: httpx2.Request) -> httpx2.Response:
        seen.append(r.headers)
        if r.url.path == "/api/show":
            return httpx2.Response(200, json={"capabilities": ["completion"]})
        return httpx2.Response(200, json={"message": {"content": "ok"}, "eval_count": 1})

    token = {"CITEGATE_OLLAMA_ACCESS_ID": "id.access", "CITEGATE_OLLAMA_ACCESS_SECRET": "s3cret"}
    s = settings(CITEGATE_OLLAMA_URL="https://ollama.test", **token)
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
    provider = OllamaProvider("https://ollama.test", client, s.ollama_headers)
    request = ChatRequest.model_validate(
        {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    )
    anyio.run(provider.complete, request, "m", 5.0)
    assert [h["cf-access-client-id"] for h in seen] == ["id.access", "id.access"]
    assert all(h["cf-access-client-secret"] == "s3cret" for h in seen)
    assert settings().ollama_headers == {}
    assert settings(CITEGATE_OLLAMA_URL="http://ollama.test", **token).ollama_headers == {}


def test_the_access_token_needs_both_parts() -> None:
    with pytest.raises(ValidationError, match="both"):
        settings(CITEGATE_OLLAMA_ACCESS_ID="id.access")


def request_from(host: str, forwarded: str | None) -> Request:
    headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
    return Request({"type": "http", "headers": headers, "client": (host, 1234)})


def test_the_caller_address_behind_cloud_run_is_the_last_forwarded_entry() -> None:
    # The caller can send its own X-Forwarded-For; Google appends the real address last.
    spoofed = request_from("169.254.1.1", "1.2.3.4, 203.0.113.9")
    assert client_address(spoofed, deployed=True) == "203.0.113.9"
    assert client_address(spoofed, deployed=False) == "169.254.1.1"  # locally: never trusted
    assert client_address(request_from("10.0.0.1", None), deployed=True) == "10.0.0.1"


def test_the_dashboard_is_served_without_hiding_the_api(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<!doctype html><title>CiteGate</title>")
    app = create_app(settings(CITEGATE_WEB_DIR=str(tmp_path)), {"fake": FakeProvider()})
    with TestClient(app) as c:
        page = c.get("/")
        assert page.status_code == 200 and "CiteGate" in page.text
        assert c.get("/api/status").json()["version"]
        assert c.get("/api/admin/session").status_code == 401  # JSON route, not the page
        assert json.loads(c.post("/v1/chat/completions", json={}).text)["error"]
