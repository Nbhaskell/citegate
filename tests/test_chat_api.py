import asyncio
import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any

import pytest
from fastapi.testclient import TestClient

from citegate.api.app import (
    COST_HEADER,
    HOSTED_MODEL,
    LOCAL_MODEL,
    MODEL_HEADER,
    TAG_HEADER,
    create_app,
)
from citegate.api.schemas import AssistantMessage, ChatRequest, FunctionCall, ToolCall
from citegate.auth.keys import create_key, revoke_key
from citegate.config import Settings
from citegate.providers.base import Completion, Provider, ProviderError, RequestRefused
from citegate.providers.fake import FakeProvider
from citegate.routing import rules
from citegate.routing.circuit import COOL_DOWN_S, CircuitBreaker
from citegate.telemetry import Telemetry
from tests.conftest import run

CANARY = "CANARY-7f3a synthetic prompt text"
TOOLS = [{"type": "function", "function": {"name": "find_vendor", "parameters": {}}}]


class ScriptedLocal:
    """Stands in for Ollama: returns one tool call, or raises what it is given."""

    name = "ollama"
    hosted = False

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.seen: list[tuple[ChatRequest, str, float]] = []

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return 0

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        self.seen.append((request, model, timeout_s))
        if self.error:
            raise self.error
        call = ToolCall(id="call_0", function=FunctionCall(name="find_vendor", arguments="{}"))
        return Completion(AssistantMessage(tool_calls=[call]), "tool_calls", 50, 5, 0)


class ScriptedHosted:
    """Stands in for Claude: reserves 400 micro-dollars, costs 300, counts its calls."""

    name = "anthropic"
    hosted = True

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def max_cost_microusd(self, request: ChatRequest, model: str) -> int:
        return 400

    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        self.calls += 1
        if self.error:
            raise self.error
        return Completion(AssistantMessage(content="Hosted reply (synthetic)."), "stop", 9, 3, 300)


Factory = Callable[..., TestClient]


@pytest.fixture
def make(db: str) -> Iterator[Factory]:
    """Builds a running app with one key (60 a minute, 1000 micro-dollars a day)."""
    names = iter(range(1000))
    with ExitStack() as stack:

        def factory(
            local: Provider | None = None,
            hosted: Provider | None = None,
            rate: int = 60,
            raise_errors: bool = True,
            breaker: CircuitBreaker | None = None,
            telemetry: Telemetry | None = None,
            **env: str,
        ) -> TestClient:
            key = run(lambda c: create_key(c, f"test-{next(names)}", rate, 1000))
            providers: dict[str, Provider] = {
                "ollama": local or ScriptedLocal(),
                "fake": FakeProvider(),
                "anthropic": hosted or ScriptedHosted(),
            }
            env = {"CITEGATE_DATABASE_URL": db} | env
            settings = Settings(_env_file=None, **env)  # type: ignore[arg-type]
            c = TestClient(
                create_app(settings, providers, breaker, telemetry),
                headers={"Authorization": f"Bearer {key}"},
                raise_server_exceptions=raise_errors,
            )
            return stack.enter_context(c)

        yield factory


def chat(c: TestClient, headers: dict[str, str] | None = None, **body: Any) -> Any:
    payload = {"model": "fake", "messages": [{"role": "user", "content": CANARY}]} | body
    return c.post("/v1/chat/completions", json=payload, headers=headers)


def add_rule(name: str, steps: list[tuple[str, str, float]], ttl_s: int = 0) -> None:
    rows = json.dumps([{"provider": p, "model": m, "timeout_s": t} for p, m, t in steps])
    run(
        lambda conn: conn.execute(
            "INSERT INTO routes (name, steps, cache_ttl_s) VALUES ($1, $2::jsonb, $3)",
            name,
            rows,
            ttl_s,
        )
    )


def ledger_rows() -> list[dict[str, Any]]:
    rows = run(lambda conn: conn.fetch("SELECT * FROM requests ORDER BY id"))
    return [dict(r) | {"attempts": json.loads(r["attempts"])} for r in rows]


def test_fake_model_answers_in_the_openai_shape_with_cost_and_headers(make: Factory) -> None:
    r = chat(make())
    assert r.status_code == 200
    body = r.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "fake"
    assert body["choices"][0]["finish_reason"] == "stop"
    assert body["choices"][0]["message"]["role"] == "assistant"
    assert body["usage"] == {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}
    assert r.headers[MODEL_HEADER] == "fake"
    assert int(r.headers[COST_HEADER]) > 0
    assert r.headers["X-Request-ID"].startswith("req_")
    assert body["id"] == "chatcmpl-" + r.headers["X-Request-ID"].removeprefix("req_")


def test_local_model_goes_to_ollama_with_its_tool_calls(make: Factory) -> None:
    local = ScriptedLocal()
    r = chat(make(local), model=LOCAL_MODEL, tools=TOOLS)
    assert r.status_code == 200
    assert r.headers[COST_HEADER] == "0"
    message = r.json()["choices"][0]["message"]
    assert message["tool_calls"][0]["function"] == {"name": "find_vendor", "arguments": "{}"}
    assert local.seen[0][1] == LOCAL_MODEL


def test_models_lists_the_route_and_no_hosted_model(make: Factory) -> None:
    data = make().get("/v1/models").json()["data"]
    assert {(m["id"], m["owned_by"]) for m in data} == {(LOCAL_MODEL, "ollama"), ("fake", "fake")}


def error(r: Any, status: int, code: str) -> dict[str, Any]:
    assert r.status_code == status
    detail: dict[str, Any] = r.json()["error"]
    assert detail["code"] == code
    assert detail["request_id"] == r.headers["X-Request-ID"]
    assert CANARY not in r.text
    return detail


def test_stream_is_refused_with_400(make: Factory) -> None:
    error(chat(make(), stream=True), 400, "stream_not_supported")


def test_unknown_model_uses_the_default_rule(make: Factory) -> None:
    local = ScriptedLocal()
    r = chat(make(local), model="no-such-model", tools=TOOLS)
    assert r.headers[MODEL_HEADER] == LOCAL_MODEL and len(local.seen) == 1


def test_unknown_model_without_a_default_rule_is_404(make: Factory) -> None:
    run(lambda conn: conn.execute("UPDATE routes SET is_default = false"))
    error(chat(make(), model="no-such-model"), 404, "model_not_found")


def test_invalid_body_names_the_field_but_not_the_text(make: Factory) -> None:
    r = chat(make(), messages=[{"role": "user", "content": CANARY, "x": 1}, {"role": "robot"}])
    assert "messages" in error(r, 400, "invalid_request")["message"]


def test_provider_failure_is_502_with_the_attempt(make: Factory) -> None:
    add_rule("local-only", [("ollama", LOCAL_MODEL, 30)])
    c = make(ScriptedLocal(ProviderError("timeout")))
    detail = error(chat(c, headers={TAG_HEADER: "local-only"}), 502, "all_models_failed")
    assert detail["attempts"] == [
        {"provider": "ollama", "model": LOCAL_MODEL, "outcome": "timeout"}
    ]


def test_refused_request_keeps_its_status_and_code(make: Factory) -> None:
    local = ScriptedLocal(RequestRefused("context_length_exceeded", "Too long."))
    error(chat(make(local), model=LOCAL_MODEL), 400, "context_length_exceeded")


def test_unhandled_error_gets_the_one_shape(make: Factory, monkeypatch: pytest.MonkeyPatch) -> None:
    c = make(raise_errors=False)

    async def broken(*args: Any) -> None:
        raise RuntimeError(CANARY)

    monkeypatch.setattr(rules, "choose", broken)
    error(chat(c), 500, "internal_error")


def test_unknown_path_uses_the_error_shape(make: Factory) -> None:
    error(make().get("/v1/nothing"), 404, "not_found")


def test_http_error_headers_are_kept(make: Factory) -> None:
    r = make().get("/v1/chat/completions")
    error(r, 405, "http_405")
    assert r.headers["Allow"] == "POST"


def test_missing_wrong_or_revoked_key_is_401(make: Factory) -> None:
    c = make()
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer cg_wrong"}):
        r = c.post("/v1/chat/completions", json={}, headers=headers)
        error(r, 401, "invalid_api_key")
        assert r.headers["WWW-Authenticate"] == "Bearer"
        assert "Server-Timing" not in r.headers
    run(lambda conn: revoke_key(conn, "test-0"))
    error(chat(c), 401, "invalid_api_key")
    error(c.get("/v1/models"), 401, "invalid_api_key")


def test_rate_limit_is_429_with_retry_after(make: Factory) -> None:
    c = make(rate=2)
    assert chat(c).status_code == 200
    assert chat(c).status_code == 200
    r = chat(c)
    error(r, 429, "rate_limited")
    assert 1 <= int(r.headers["Retry-After"]) <= 60


def test_no_database_is_503() -> None:
    c = TestClient(create_app(Settings(_env_file=None), {"fake": FakeProvider()}))
    error(chat(c), 503, "database_not_configured")


def test_hosted_model_is_403_while_hosted_is_off(make: Factory) -> None:
    hosted = ScriptedHosted()
    error(chat(make(hosted=hosted), model=HOSTED_MODEL), 403, "hosted_not_allowed")
    assert hosted.calls == 0


def test_no_hosted_call_after_the_budget_is_used_up(make: Factory) -> None:
    hosted = ScriptedHosted()
    c = make(hosted=hosted, CITEGATE_ALLOW_HOSTED="true")
    assert HOSTED_MODEL in {m["id"] for m in c.get("/v1/models").json()["data"]}
    # Each call reserves 400 and spends 300: 0, 300 and 600 leave room; 900 + 400 > 1000.
    for _ in range(3):
        r = chat(c, model=HOSTED_MODEL)
        assert r.status_code == 200
        assert r.headers[COST_HEADER] == "300"
    error(chat(c, model=HOSTED_MODEL), 402, "budget_exceeded")
    assert hosted.calls == 3
    assert c.get("/api/status").json()["spend_usd_today"] == "0.0009"


def test_global_budget_stops_hosted_calls(make: Factory) -> None:
    c = make(CITEGATE_ALLOW_HOSTED="true", CITEGATE_GLOBAL_DAILY_LIMIT_USD="0.0005")
    assert chat(c, model=HOSTED_MODEL).status_code == 200
    assert "global" in error(chat(c, model=HOSTED_MODEL), 402, "budget_exceeded")["message"]


def test_failed_hosted_call_counts_the_whole_reservation(make: Factory) -> None:
    c = make(hosted=ScriptedHosted(ProviderError("timeout")), CITEGATE_ALLOW_HOSTED="true")
    error(chat(c, model=HOSTED_MODEL), 502, "all_models_failed")
    assert c.get("/api/status").json()["spend_usd_today"] == "0.0004"


def test_refused_hosted_call_releases_the_reservation(make: Factory) -> None:
    refused = ScriptedHosted(RequestRefused("invalid_messages", "No."))
    c = make(hosted=refused, CITEGATE_ALLOW_HOSTED="true")
    error(chat(c, model=HOSTED_MODEL), 400, "invalid_messages")
    assert c.get("/api/status").json()["spend_usd_today"] == "0"
    row = run(lambda conn: conn.fetchrow("SELECT * FROM budget_days WHERE scope = 'global'"))
    assert row["reserved_microusd"] == 0


def test_rejected_body_does_not_use_the_rate_limit(make: Factory) -> None:
    c = make(rate=1)
    error(chat(c, stream=True), 400, "stream_not_supported")
    assert chat(c).status_code == 200


def test_unreachable_database_is_503_and_status_says_error() -> None:
    url = "postgresql://citegate:x@127.0.0.1:1/citegate"
    settings = Settings(_env_file=None, CITEGATE_DATABASE_URL=url)
    with TestClient(create_app(settings, {"fake": FakeProvider()})) as c:
        assert c.get("/api/status").json()["database"] == "error"
        error(chat(c), 503, "database_unavailable")


class SlowLocal(ScriptedLocal):
    async def complete(self, request: ChatRequest, model: str, timeout_s: float) -> Completion:
        await asyncio.sleep(5)
        return await super().complete(request, model, timeout_s)


def test_tag_wins_over_the_model(make: Factory) -> None:
    local = ScriptedLocal()
    r = chat(make(local), headers={TAG_HEADER: "fake"}, model=LOCAL_MODEL)
    assert r.headers[MODEL_HEADER] == "fake" and local.seen == []


def test_unknown_tag_is_404(make: Factory) -> None:
    error(chat(make(), headers={TAG_HEADER: "nothing"}), 404, "route_not_found")


def test_failed_local_falls_back_and_the_ledger_shows_both_attempts(make: Factory) -> None:
    r = chat(make(ScriptedLocal(ProviderError("http_500"))), model=LOCAL_MODEL, tools=TOOLS)
    assert r.status_code == 200
    assert r.headers[MODEL_HEADER] == "fake" and r.headers[COST_HEADER] == "120"
    [row] = ledger_rows()
    assert row["attempts"] == [
        {"provider": "ollama", "model": LOCAL_MODEL, "outcome": "http_500"},
        {"provider": "fake", "model": "fake", "outcome": "ok"},
    ]
    assert row["route"] == LOCAL_MODEL and row["model_answered"] == "fake"
    assert (row["status"], row["cost_microusd"], row["cache_hit"]) == (200, 120, False)
    assert row["request_id"] == r.headers["X-Request-ID"]


def test_unusable_answer_falls_back(make: Factory) -> None:
    r = chat(make(ScriptedLocal()), model=LOCAL_MODEL)  # it calls a tool the request lacks
    assert r.headers[MODEL_HEADER] == "fake"
    assert ledger_rows()[0]["attempts"][0]["outcome"] == "unknown_tool"


def test_step_timeout_falls_back(make: Factory) -> None:
    add_rule("quick", [("ollama", LOCAL_MODEL, 0.05), ("fake", "fake", 30)])
    r = chat(make(SlowLocal()), headers={TAG_HEADER: "quick"}, tools=TOOLS)
    assert r.headers[MODEL_HEADER] == "fake"
    assert ledger_rows()[0]["attempts"][0]["outcome"] == "timeout"


def test_errors_are_in_the_ledger_too(make: Factory) -> None:
    add_rule("local-only", [("ollama", LOCAL_MODEL, 30)])
    chat(make(ScriptedLocal(ProviderError("connection"))), headers={TAG_HEADER: "local-only"})
    [row] = ledger_rows()
    assert (row["status"], row["model_answered"], row["route"]) == (502, None, "local-only")


def test_open_circuit_skips_the_provider(make: Factory) -> None:
    now = [0.0]
    local = ScriptedLocal(ProviderError("connection"))
    c = make(local, breaker=CircuitBreaker(clock=lambda: now[0]))
    for _ in range(3):
        chat(c, model=LOCAL_MODEL)
    assert chat(c, model=LOCAL_MODEL).headers[MODEL_HEADER] == "fake"
    assert len(local.seen) == 3  # the fourth request did not call it
    assert ledger_rows()[-1]["attempts"][0]["outcome"] == "circuit_open"
    now[0] += COOL_DOWN_S
    local.error = None
    assert chat(c, model=LOCAL_MODEL, tools=TOOLS).headers[MODEL_HEADER] == LOCAL_MODEL


def test_temperature_zero_repeat_is_a_cache_hit_at_cost_0(make: Factory) -> None:
    c = make()
    first = chat(c, temperature=0)
    second = chat(c, temperature=0, user="another-user-field")
    assert first.headers[COST_HEADER] == "120" and second.headers[COST_HEADER] == "0"
    assert second.json()["choices"] == first.json()["choices"]
    assert second.json()["id"] != first.json()["id"]
    rows = ledger_rows()
    assert [r["cache_hit"] for r in rows] == [False, True]
    assert rows[1]["cost_microusd"] == 0 and rows[1]["model_answered"] == "fake"


def test_other_requests_are_not_cache_hits(make: Factory) -> None:
    c = make()
    chat(c, temperature=0)
    chat(c)  # no temperature: not cached
    chat(c, temperature=0.5)
    chat(c, temperature=0, messages=[{"role": "user", "content": "other synthetic text"}])
    assert not any(r["cache_hit"] for r in ledger_rows())


def test_no_prompt_text_in_ledger_or_cache(make: Factory) -> None:
    c = make()
    chat(c, temperature=0)
    chat(c, temperature=0)
    tables = run(
        lambda conn: conn.fetchval(
            "SELECT (SELECT json_agg(r)::text FROM requests r)"
            " || (SELECT json_agg(e)::text FROM cache_entries e)"
        )
    )
    assert "CANARY" not in tables and "Fake provider reply" in tables


def test_unexpected_provider_error_falls_back_with_its_type_only(make: Factory) -> None:
    r = chat(make(ScriptedLocal(RuntimeError(CANARY))), model=LOCAL_MODEL)
    assert r.headers[MODEL_HEADER] == "fake"
    assert ledger_rows()[0]["attempts"][0]["outcome"] == "RuntimeError"


def test_refusal_lists_the_refused_step_in_the_ledger(make: Factory) -> None:
    local = ScriptedLocal(RequestRefused("context_length_exceeded", "Too long."))
    chat(make(local), model=LOCAL_MODEL)
    [row] = ledger_rows()
    assert row["status"] == 400
    assert row["attempts"] == [
        {"provider": "ollama", "model": LOCAL_MODEL, "outcome": "context_length_exceeded"}
    ]


def test_a_trial_without_a_verdict_is_released(make: Factory) -> None:
    now = [0.0]
    breaker = CircuitBreaker(clock=lambda: now[0])
    for _ in range(3):
        breaker.failure("ollama")
    now[0] += COOL_DOWN_S
    refused = ScriptedLocal(RequestRefused("context_length_exceeded", "Too long."))
    c = make(refused, breaker=breaker)
    error(chat(c, model=LOCAL_MODEL), 400, "context_length_exceeded")
    assert breaker.allow("ollama")  # the next request may try again


def test_fake_fail_falls_back_and_server_timing_splits_gateway_and_provider_time(
    make: Factory,
) -> None:
    add_rule("failover", [("fake", "fake-fail", 5), ("fake", "fake", 5)])
    r = chat(make(SlowLocal()), headers={TAG_HEADER: "failover"})
    assert r.status_code == 200 and r.headers[MODEL_HEADER] == "fake"
    assert [a["outcome"] for a in ledger_rows()[0]["attempts"]] == ["fake_failure", "ok"]
    timing = dict(part.strip().split(";dur=") for part in r.headers["Server-Timing"].split(","))
    assert float(timing["gateway"]) >= 0 and float(timing["provider"]) >= 0
    add_rule("slow", [("ollama", LOCAL_MODEL, 10)])
    slow = chat(make(SlowLocal()), headers={TAG_HEADER: "slow"})
    timing = dict(p.strip().split(";dur=") for p in slow.headers["Server-Timing"].split(","))
    assert float(timing["provider"]) >= 5000 > float(timing["gateway"])
