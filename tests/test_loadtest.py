from typing import Any

from loadtest.run import render, summarize, verdicts


def k6_metrics(name: str, fails: int, passes: int, limited: int, p95: float) -> dict[str, Any]:
    trend = {"p(50)": 2.0, "p(95)": p95, "p(99)": p95 + 1}
    return {
        f"errors_{name}": {"values": {"rate": passes / (passes + fails), "passes": passes,
                                      "fails": fails}},
        f"limited_{name}": {"values": {"count": limited}},
        f"latency_{name}": {"values": trend},
        f"overhead_{name}": {"values": trend},
    }  # fmt: skip


def test_summary_counts_errors_apart_from_429s_and_judges_the_targets() -> None:
    # k6 Rate: "passes" are the requests where the error flag was true.
    run: dict[str, Any] = {
        "target": "local", "run_at": "2026-12-16T12:00:00+00:00", "vus": 10, "seconds": 30,
        "cold_start_ms": None, "warm_ms": None,
        "scenarios": {
            "cache_miss": summarize(
                k6_metrics("cache_miss", fails=995, passes=5, limited=0, p95=60.0), "cache_miss"
            ),
            "over_limit": summarize(
                k6_metrics("over_limit", fails=500, passes=0, limited=440, p95=5.0), "over_limit"
            ),
        },
    }  # fmt: skip
    assert run["scenarios"]["cache_miss"]["requests"] == 1000
    assert verdicts(run) == [
        ("Gateway overhead p95, cache miss: under 50 ms", "60.0 ms", "miss"),
        ("Error rate, cache_miss: under 1% (429s apart)", "0.50% (0 429s)", "pass"),
        ("Error rate, over_limit: under 1% (429s apart)", "0.00% (440 429s)", "pass"),
    ]
    assert "| over_limit | 500 | 0.00% | 440 |" in render([run])


def test_a_scenario_without_any_200_still_summarizes() -> None:
    metrics = k6_metrics("x", fails=0, passes=3, limited=0, p95=1.0)
    del metrics["latency_x"], metrics["overhead_x"]
    s = summarize(metrics, "x")
    assert (s["error_rate"], s["p95_ms"], s["overhead_p50_ms"]) == (1.0, 0.0, None)


def test_a_run_without_any_cache_miss_answer_misses_the_overhead_target() -> None:
    metrics = k6_metrics("cache_miss", fails=0, passes=3, limited=0, p95=1.0)
    del metrics["latency_cache_miss"], metrics["overhead_cache_miss"]
    run: dict[str, Any] = {
        "target": "cloud",
        "scenarios": {"cache_miss": summarize(metrics, "cache_miss")},
    }
    assert verdicts(run)[0][1:] == ("no data", "miss")
