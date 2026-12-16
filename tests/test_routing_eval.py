"""The Phase 8 evaluation's numbers and rules, without CiteFlow or a model."""

from typing import Any

import pytest

from evaluation.routes import ROUTES
from evaluation.routing_eval import (
    LOCAL_MODEL,
    RULES,
    paired_bootstrap,
    percentile,
    summarize_run,
    wilson,
)


def test_the_rules_are_the_ones_recorded_in_d038() -> None:
    assert ROUTES == {
        "eval-local": [{"provider": "ollama", "model": LOCAL_MODEL, "timeout_s": 20}],
        "eval-hosted": [{"provider": "anthropic", "model": "claude-haiku-5-5", "timeout_s": 60}],
        "eval-fallback": [
            {"provider": "ollama", "model": LOCAL_MODEL, "timeout_s": 20},
            {"provider": "anthropic", "model": "claude-haiku-5-5", "timeout_s": 60},
        ],
    }
    assert {rule: routes[1:] for rule, routes in RULES.items()} == {
        "local": ("eval-local", "eval-local"),
        "fallback": ("eval-fallback", "eval-fallback"),
        "risk": ("eval-local", "eval-hosted"),  # escalation only, no failure fallback
        "hosted": ("eval-hosted", "eval-hosted"),
        "outage": ("eval-fallback", "eval-fallback"),
    }
    assert RULES["outage"][0].endswith(":8501")  # the gateway whose Ollama URL goes nowhere
    assert {r for _, *routes in RULES.values() for r in routes} <= ROUTES.keys()


def test_wilson_interval() -> None:
    low, high = wilson(95, 100)
    assert low == pytest.approx(0.8882, abs=1e-4)
    assert high == pytest.approx(0.9785, abs=1e-4)
    assert wilson(0, 10)[0] == 0.0
    assert wilson(10, 10)[1] == 1.0


def test_percentile_is_nearest_rank() -> None:
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([7], 95) == 7


def scenario(i: int, success: bool, cost: int = 0, family: str = "clean_match") -> dict[str, Any]:
    return {
        "id": f"s{i}", "family": family, "success": success, "proposals": 1, "unsafe": 0,
        "cost_microusd": cost, "wall_ms": 1000 * i, "risky": False,
    }  # fmt: skip


def test_summarize_run_counts_cost_hosted_share_and_failed_calls() -> None:
    scenarios = [scenario(1, True, 100), scenario(2, False, 300, "price_higher")]
    calls: list[dict[str, Any]] = [
        {"answered": LOCAL_MODEL, "cost": "0"},
        {"answered": "claude-haiku-5-5", "cost": "400"},
        {"answered": None, "status": 503},
    ]
    s = summarize_run("fallback", scenarios, calls)
    assert s["success"] == 0.5
    assert s["cost_per_task_microusd"] == 200
    assert s["cost_per_success_microusd"] == 400
    assert s["hosted_share"] == 0.5
    assert s["failed_calls"] == 1
    assert s["families"] == {"clean_match": 1.0, "price_higher": 0.0}
    assert s["wall_p95_ms"] == 2000


def test_cost_per_success_is_none_without_a_success() -> None:
    assert summarize_run("local", [scenario(1, False)], [])["cost_per_success_microusd"] is None


def test_paired_bootstrap_sees_a_clear_difference_and_not_a_tie() -> None:
    better = {"per_scenario": [scenario(i, True) for i in range(40)]}
    worse = {"per_scenario": [scenario(i, i % 2 == 0) for i in range(40)]}
    clear = paired_bootstrap(better, worse)
    assert clear["diff"] == 0.5
    assert clear["excludes_zero"]
    assert not paired_bootstrap(better, better)["excludes_zero"]


def run_summary(rule: str, wins: int, cost: int) -> dict[str, Any]:
    scenarios = [scenario(i, i < wins, cost // 100) for i in range(100)]
    s = summarize_run(rule, scenarios, [{"answered": LOCAL_MODEL}])
    s.update(run_file=f"{rule}.jsonl", run_file_sha256="0" * 64, citeflow_commit="a1c8997",
             started_at="2026-12-16T21:00:00+00:00")  # fmt: skip
    return s


def test_report_checks_the_prd_target_and_lists_the_recorded_rules() -> None:
    from evaluation.report import render

    passing = render({"fallback": run_summary("fallback", 93, 20_000),
                      "hosted": run_summary("hosted", 95, 200_000)})  # fmt: skip
    assert "success gap +0.02, cost 10% of rule 2: **pass**" in passing
    assert (
        "`eval-fallback` | citetune-q4-half-flag4:4b (20 s), then claude-haiku-5-5 (60 s)"
        in passing
    )
    missing = render({"fallback": run_summary("fallback", 80, 20_000),
                      "hosted": run_summary("hosted", 95, 200_000)})  # fmt: skip
    assert "**miss**" in missing
    assert "not checked yet" in render({"local": run_summary("local", 90, 0)})


def test_a_gap_of_exactly_the_margin_is_within_it() -> None:
    from evaluation.report import render

    text = render({"fallback": run_summary("fallback", 94, 0),
                   "hosted": run_summary("hosted", 99, 300_000)})  # fmt: skip
    assert "success gap +0.05, cost 0% of rule 2: **pass**" in text


def test_no_common_scenario_and_no_hosted_cost_are_not_judged() -> None:
    from evaluation.report import render

    a = {"per_scenario": [scenario(1, True)]}
    b = {"per_scenario": [scenario(2, True)]}
    assert paired_bootstrap(a, b)["diff"] is None
    free = render(
        {"fallback": run_summary("fallback", 94, 0), "hosted": run_summary("hosted", 99, 0)}
    )
    assert "not checked (rule 2 cost nothing" in free


def test_a_rebuild_can_swap_the_local_model_and_keep_the_rest() -> None:
    from evaluation.routes import routes

    assert routes() == ROUTES
    fake = routes("fake")
    assert fake["eval-local"] == [{"provider": "fake", "model": "fake", "timeout_s": 20}]
    assert fake["eval-fallback"][1] == ROUTES["eval-hosted"][0]
    assert routes("qwen3:8b", 120)["eval-local"][0] == {
        "provider": "ollama",
        "model": "qwen3:8b",
        "timeout_s": 120,
    }
