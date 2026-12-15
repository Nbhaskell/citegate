# ruff: noqa: F811  (the `make` fixture is imported from test_chat_api and used as a parameter)
import json
import logging
from typing import Any

import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from citegate.api.app import LOCAL_MODEL
from citegate.providers.base import ProviderError
from citegate.routing import rules
from citegate.telemetry import Telemetry, parse_headers
from tests.test_chat_api import (  # noqa: F401 (make is a fixture)
    CANARY,
    TOOLS,
    Factory,
    ScriptedLocal,
    chat,
    ledger_rows,
    make,
)


class Recorder:
    def __init__(self) -> None:
        self.spans = InMemorySpanExporter()
        self.metrics = InMemoryMetricReader()
        self.telemetry = Telemetry(
            span_processor=SimpleSpanProcessor(self.spans), metric_reader=self.metrics
        )

    def finished(self) -> list[ReadableSpan]:
        return list(self.spans.get_finished_spans())

    def totals(self) -> dict[str, float]:
        out: dict[str, float] = {}
        data = self.metrics.get_metrics_data()
        assert data is not None
        for resource in data.resource_metrics:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    points: Any = metric.data.data_points
                    value = sum(getattr(p, "sum", getattr(p, "value", 0)) for p in points)
                    out[metric.name] = out.get(metric.name, 0) + value
                    if metric.name == "citegate.latency":
                        out["citegate.latency.count"] = sum(p.count for p in points)
        return out


def test_parse_headers() -> None:
    assert parse_headers("a=1, b = x=y,bad") == {"a": "1", "b": "x=y"}
    assert parse_headers(None) == {}


def test_each_request_is_one_trace_with_its_steps(make: Factory) -> None:
    rec = Recorder()
    c = make(ScriptedLocal(ProviderError("http_500")), telemetry=rec.telemetry)
    assert c.get("/api/status").json()["tracing"] == "on"
    r = chat(c, model=LOCAL_MODEL, tools=TOOLS, temperature=0)
    spans = rec.finished()
    assert len({s.context.trace_id for s in spans}) == 1
    [root] = [s for s in spans if s.parent is None]
    assert root.name == "gateway.request"
    names = [s.name for s in sorted(spans, key=lambda s: s.start_time or 0) if s is not root]
    assert names == ["auth", "limits", "cache", "provider.attempt", "provider.attempt", "ledger"]
    assert all(
        s.parent and s.parent.span_id == root.context.span_id for s in spans if s is not root
    )
    assert all((s.end_time or 0) > (s.start_time or 0) for s in spans)  # step times
    attempts = [dict(s.attributes or {}) for s in spans if s.name == "provider.attempt"]
    assert [a["outcome"] for a in attempts] == ["http_500", "ok"]
    attrs = dict(root.attributes or {})
    assert attrs["request_id"] == r.headers["X-Request-ID"]
    assert (attrs["status"], attrs["route"], attrs["model"]) == (200, LOCAL_MODEL, "fake")
    assert (attrs["cost_microusd"], attrs["attempts"]) == (120, 2)


def test_ledger_totals_match_the_metrics(make: Factory) -> None:
    rec = Recorder()
    c = make(ScriptedLocal(ProviderError("connection")), rate=6, telemetry=rec.telemetry)
    chat(c, temperature=0)  # fake: 120
    chat(c, temperature=0)  # cache hit: 0
    chat(c, model=LOCAL_MODEL)  # fallback to fake: 120
    chat(c, stream=True)  # 400, before the rate limit
    c.post("/v1/chat/completions", json={"model": "fake"})  # 400 invalid body
    chat(c, headers={"X-CiteGate-Tag": "nothing"})  # 404
    for _ in range(3):
        chat(c)  # 2 more answers (hits 5 and 6), then 429
    c.post("/v1/chat/completions", json={}, headers={"Authorization": "Bearer cg_wrong"})  # 401
    rows = ledger_rows()
    totals = rec.totals()
    # every request with a valid key has a row; the 401 has no key, so only the metrics count it
    assert sorted(r["status"] for r in rows) == [200] * 5 + [400, 400, 404, 429]
    assert totals["citegate.requests"] == len(rows) + 1
    assert totals["citegate.latency.count"] == len(rows) + 1
    assert totals["citegate.errors"] == sum(r["status"] >= 400 for r in rows) + 1
    assert totals["citegate.cost_microusd"] == sum(r["cost_microusd"] for r in rows) == 480
    assert totals["citegate.cache_hits"] == sum(r["cache_hit"] for r in rows) == 1
    assert totals["citegate.fallbacks"] == 1


def test_canary_never_reaches_spans_or_logs(
    make: Factory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    rec = Recorder()
    c = make(ScriptedLocal(RuntimeError(CANARY)), raise_errors=False, telemetry=rec.telemetry)
    chat(c, model=LOCAL_MODEL, temperature=0)  # provider raises with the text, then fallback
    chat(c, model=LOCAL_MODEL, temperature=0)  # cache hit
    chat(c, stream=True)
    chat(c, messages=[{"role": "user", "content": CANARY, "x": 1}, {"role": "robot"}])

    async def broken(*args: Any) -> None:
        raise RuntimeError(CANARY)

    monkeypatch.setattr(rules, "choose", broken)
    assert chat(c).status_code == 500
    dumped = json.dumps(
        [
            {
                "name": s.name,
                "attributes": dict(s.attributes or {}),
                "events": [(e.name, dict(e.attributes or {})) for e in s.events],
                "status": s.status.description,
            }
            for s in rec.finished()
        ]
    )
    assert len(rec.finished()) > 10
    assert "CANARY" not in dumped
    assert "CANARY" not in caplog.text
    assert "RuntimeError" in caplog.text  # the failures were logged, by type only


def test_hosted_off_skip_is_not_a_fallback(make: Factory) -> None:
    from tests.test_chat_api import add_rule

    rec = Recorder()
    c = make(telemetry=rec.telemetry)
    add_rule("mixed", [("anthropic", "claude-haiku-5-5", 30), ("fake", "fake", 30)])
    assert chat(c, model="mixed").headers["X-CiteGate-Model"] == "fake"
    assert rec.totals().get("citegate.fallbacks", 0) == 0


def test_otlp_endpoint_needs_a_scheme() -> None:
    from pydantic import ValidationError

    from citegate.config import Settings

    with pytest.raises(ValidationError):
        Settings(CITEGATE_OTLP_ENDPOINT="127.0.0.1:4318")
    assert Settings(CITEGATE_OTLP_ENDPOINT="").otlp_endpoint is None
