# ruff: noqa: F811  (the `make` fixture is imported from test_chat_api and used as a parameter)
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from citegate.api.admin import MAX_FAILURES, WINDOW_SECONDS, LoginLimiter, hasher
from citegate.db import demo
from tests.conftest import run
from tests.test_chat_api import CANARY, Factory, chat, error, make  # noqa: F401

PASSWORD = "correct horse battery"
HASH = hasher.hash(PASSWORD)


@pytest.fixture
def admin(make: Factory) -> TestClient:
    return make(CITEGATE_ADMIN_PASSWORD_HASH=HASH)


def login(c: TestClient, password: str = PASSWORD) -> Any:
    return c.post("/api/admin/login", json={"password": password})


def test_screens_need_a_session(admin: TestClient) -> None:
    for path in ["session", "overview", "requests", "requests/1", "keys", "routes", "loadtests"]:
        error(admin.get(f"/api/admin/{path}"), 401, "not_logged_in")
    error(admin.post("/api/admin/keys", json={}), 401, "not_logged_in")


def test_login_logout_and_cookie(admin: TestClient) -> None:
    error(login(admin, "wrong"), 401, "login_failed")
    r = login(admin)
    assert r.json() == {"logged_in": True}
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert admin.get("/api/admin/session").status_code == 200
    assert admin.post("/api/admin/logout").status_code == 204
    error(admin.get("/api/admin/session"), 401, "not_logged_in")


def test_login_without_a_configured_hash(make: Factory) -> None:
    error(login(make()), 503, "admin_not_configured")


def test_login_rate_limit(admin: TestClient) -> None:
    for _ in range(MAX_FAILURES):
        error(login(admin, "wrong"), 401, "login_failed")
    error(login(admin), 429, "too_many_attempts")  # even the right password, for a while


def test_limiter_forgets_old_failures() -> None:
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    for _ in range(MAX_FAILURES):
        limiter.fail("a")
    assert limiter.blocked("a") and not limiter.blocked("b")
    now[0] += WINDOW_SECONDS
    assert not limiter.blocked("a") and limiter.failures == {}


def test_writes_from_another_site_are_refused(admin: TestClient) -> None:
    evil = {"Origin": "https://evil.example"}
    r = admin.post("/api/admin/login", json={"password": PASSWORD}, headers=evil)
    error(r, 403, "bad_origin")
    login(admin)
    error(admin.delete("/api/admin/keys/x", headers=evil), 403, "bad_origin")
    ok = {"Origin": "http://testserver"}
    error(admin.delete("/api/admin/keys/x", headers=ok), 404, "not_found")


def test_keys_create_show_once_and_revoke(admin: TestClient) -> None:
    login(admin)
    r = admin.post(
        "/api/admin/keys",
        json={"name": "new-app", "rate_per_minute": 30, "daily_limit_usd": "0.25"},
    )
    assert r.status_code == 201
    key = r.json()["key"]
    assert key.startswith("cg_")
    listed = {k["name"]: k for k in admin.get("/api/admin/keys").json()}
    assert listed["new-app"]["daily_limit_microusd"] == 250_000
    assert key not in admin.get("/api/admin/keys").text  # only the hash is kept
    again = {"name": "new-app", "rate_per_minute": 30, "daily_limit_usd": "0"}
    error(admin.post("/api/admin/keys", json=again), 409, "key_exists")
    bad = {"name": "bad name!", "rate_per_minute": 0, "daily_limit_usd": "-1"}
    error(admin.post("/api/admin/keys", json=bad), 400, "invalid_request")
    assert admin.delete("/api/admin/keys/new-app").status_code == 204
    revoked = {k["name"]: k for k in admin.get("/api/admin/keys").json()}["new-app"]
    assert revoked["revoked_at"] is not None


def test_routes_read_and_write(admin: TestClient) -> None:
    login(admin)
    names = [r["name"] for r in admin.get("/api/admin/routes").json()]
    assert names[0] == "citetune-q4-half-flag4:4b"  # the default first
    rule = {"steps": [{"provider": "fake", "model": "fake", "timeout_s": 5}], "cache_ttl_s": 60}
    r = admin.put("/api/admin/routes/new-rule", json=rule | {"is_default": True})
    assert r.status_code == 200
    routes = {x["name"]: x for x in admin.get("/api/admin/routes").json()}
    assert routes["new-rule"]["is_default"]
    assert not routes["citetune-q4-half-flag4:4b"]["is_default"]  # only one default
    # the gateway uses the new default for an unknown model at once
    assert chat(admin, model="anything").headers["X-CiteGate-Model"] == "fake"
    bad = {"steps": [{"provider": "openai", "model": "x", "timeout_s": 5}], "cache_ttl_s": 0}
    error(admin.put("/api/admin/routes/x", json=bad), 400, "unknown_provider")
    error(admin.put("/api/admin/routes/x", json=rule | {"steps": []}), 400, "invalid_request")
    # the default rule cannot be unset, only replaced
    r = admin.put("/api/admin/routes/new-rule", json=rule | {"is_default": False})
    error(r, 409, "default_required")


def test_overview_requests_and_loadtests_on_demo_data(admin: TestClient) -> None:
    rows, tests = run(lambda c: demo.seed(c, datetime.now(UTC)))
    assert (rows, tests) == (demo.ROWS, len(demo.LOAD_TESTS))
    assert run(lambda c: demo.seed(c, datetime.now(UTC))) == (0, 0)  # a second run adds nothing
    chat(admin)  # one real request, with the canary in its prompt
    login(admin)
    week = admin.get("/api/admin/overview?hours=168").json()
    assert week["requests"] == demo.ROWS + 1
    assert sum(g["requests"] for g in week["by_key"]) == week["requests"]
    assert sum(b["requests"] for b in week["series"]) == week["requests"]
    assert sum(g["cost_microusd"] for g in week["by_model"]) == week["cost_microusd"]
    assert week["fallbacks"] > 0 and week["cache_hits"] > 0 and week["errors"] > 0
    page = admin.get("/api/admin/requests?limit=50").json()
    assert len(page["rows"]) == 50 and page["next_before"] == page["rows"][-1]["id"]
    after = admin.get(f"/api/admin/requests?limit=50&before={page['next_before']}").json()
    times = [r["created_at"] for r in page["rows"] + after["rows"]]
    assert times == sorted(times, reverse=True)  # newest first across the two pages
    assert not {r["id"] for r in page["rows"]} & {r["id"] for r in after["rows"]}
    errors = admin.get("/api/admin/requests?outcome=error&limit=200").json()["rows"]
    assert errors and all(r["status"] >= 400 for r in errors)
    one = admin.get(f"/api/admin/requests/{page['rows'][0]['id']}").json()
    assert one["request_id"] == page["rows"][0]["request_id"]
    error(admin.get("/api/admin/requests/999999"), 404, "not_found")
    loads = admin.get("/api/admin/loadtests").json()
    assert len(loads) == 3 and all(t["synthetic"] for t in loads)
    for path in ["overview", "requests", "keys", "routes", "loadtests"]:
        assert CANARY not in admin.get(f"/api/admin/{path}").text
    error(admin.get("/api/admin/overview?hours=0"), 400, "invalid_request")


def test_empty_database(admin: TestClient) -> None:
    login(admin)
    o = admin.get("/api/admin/overview").json()
    assert (o["requests"], o["p50_latency_ms"], o["series"]) == (0, None, [])
    assert admin.get("/api/admin/requests").json() == {"rows": [], "next_before": None}
    assert admin.get("/api/admin/loadtests").json() == []
