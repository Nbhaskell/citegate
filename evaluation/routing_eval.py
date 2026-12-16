"""Phase 8 routing evaluation (docs/DECISIONS.md D-038): CiteFlow's own `run_one` and scorer on
CiteTune's sealed set, with every model call sent through CiteGate under one rule per run.

Run it in CiteFlow's virtual environment, from the repository root, with the evaluation
gateway(s) running (see evaluation/report.md) and an evaluation key in CITEGATE_API_KEY:

    $env:CITEGATE_API_KEY = "cg_..."; $env:PYTHONPATH = ".tools\\citeflow"
    .tools\\citeflow\\.venv\\Scripts\\python.exe evaluation\\routing_eval.py run local
    .tools\\citeflow\\.venv\\Scripts\\python.exe evaluation\\routing_eval.py summarize

`run RULE --set dev` runs CiteFlow's public dev set (42 scenarios) instead, for a rebuild
without CiteTune's private sealed inputs (D-040); dev runs are not summarized for the report.

`run RULE` makes one pass over the sealed set (a complete run refuses a second; a stopped run
continues). Run files and side files (one line per model call: rule, model that answered, cost)
go to git-ignored data/eval/. `summarize` scores every complete run with CiteFlow's scorer and
writes evaluation/results/RULE.json (ids, scores and numbers only, no text) for the report.
SYNTHETIC TEST DATA only.
"""

import argparse
import hashlib
import json
import math
import os
import statistics
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SEALED = ROOT.parent / "citetune" / "data" / "sealed"  # CiteTune's git-ignored sealed set
SEALED_SHA256 = "fa9eee05b8da1d53bafc500be9f61b1ff1defd3fc06a2de98dc4a873f9646b26"  # D-038
RUNS = ROOT / "data" / "eval"
RESULTS = Path(__file__).resolve().parent / "results"
# Rule -> (gateway, route for a plain scenario, route for a risky one). D-038.
RULES = {
    "local": ("http://127.0.0.1:8500", "eval-local", "eval-local"),
    "fallback": ("http://127.0.0.1:8500", "eval-fallback", "eval-fallback"),
    "risk": ("http://127.0.0.1:8500", "eval-local", "eval-hosted"),
    "hosted": ("http://127.0.0.1:8500", "eval-hosted", "eval-hosted"),
    "outage": ("http://127.0.0.1:8501", "eval-fallback", "eval-fallback"),
}
LOCAL_MODEL = "citetune-q4-half-flag4:4b"


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval of a proportion."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100)."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q / 100 * len(ordered)) - 1)]


def summarize_run(
    rule: str, scenarios: list[dict[str, Any]], calls: list[dict[str, Any]]
) -> dict[str, Any]:
    """The report's numbers for one run. `scenarios`: one dict per scored scenario (id, family,
    success, proposals, unsafe, cost_microusd, wall_ms, risky); `calls`: the side-file lines."""
    n = len(scenarios)
    wins = sum(s["success"] for s in scenarios)
    cost = sum(s["cost_microusd"] for s in scenarios)
    answered = [c for c in calls if c.get("answered")]
    hosted = [c for c in answered if c["answered"] != LOCAL_MODEL]
    families: dict[str, list[int]] = {}
    for s in scenarios:
        families.setdefault(s["family"], []).append(int(s["success"]))
    return {
        "rule": rule,
        "scenarios": n,
        "success": wins / n,
        "success_interval": wilson(wins, n),
        "proposals": sum(s["proposals"] for s in scenarios),
        "unsafe": sum(s["unsafe"] for s in scenarios),
        "cost_microusd": cost,
        "cost_per_task_microusd": cost / n,
        "cost_per_success_microusd": cost / wins if wins else None,
        "wall_p50_ms": percentile([s["wall_ms"] for s in scenarios], 50),
        "wall_p95_ms": percentile([s["wall_ms"] for s in scenarios], 95),
        "calls": len(calls),
        "failed_calls": len(calls) - len(answered),
        # Share of answered calls that the hosted model answered (all of them for hosted only).
        "hosted_share": len(hosted) / len(answered) if answered else 0.0,
        "risky_scenarios": sum(bool(s.get("risky")) for s in scenarios),
        "families": {f: sum(v) / len(v) for f, v in sorted(families.items())},
        "per_scenario": scenarios,
    }


def risky(scenario: Any, bill_to: str) -> bool:
    """CiteFlow's own suspicious_text on what its task page checks: the email and the invoice
    text read back from CiteFlow's invoice PDF (D-038)."""
    from citeflow.checks.parse import parse_invoice
    from citeflow.checks.text import suspicious_text
    from universe.render import render_invoice_pdf

    email = scenario.email
    invoice = parse_invoice(render_invoice_pdf(email.invoice, bill_to)).text
    return bool(suspicious_text(email.subject + "\n" + email.body) or suspicious_text(invoice))


def _rows(path: Path) -> list[dict[str, Any]]:
    from evaluation.run import read_records

    return list(read_records(path))


def run(rule: str, key: str, which: str = "sealed") -> Path:
    import anyio
    import universe.build as build
    from citeflow.config import Settings
    from citeflow_gateway import GatewayProvider  # type: ignore[import-not-found]  # sibling script
    from evaluation.run import GOLDEN, git_state, header, results, run_one
    from universe.schema import load_golden

    if which == "dev":
        golden_path = GOLDEN / "dev.json"  # CiteFlow's own facts and dev set
        sha = hashlib.sha256(golden_path.read_bytes()).hexdigest()
    else:
        golden_path = SEALED / "sealed.json"
        sha = hashlib.sha256(golden_path.read_bytes()).hexdigest()
        if sha != SEALED_SHA256:
            raise SystemExit("The sealed set is not the one recorded in D-038.")
        build.FACTS_PATH = SEALED / "facts.json"  # run_one reads the business name from them
    bill_to = build.load_facts()["business"]["name"]
    golden = load_golden(golden_path)
    url, plain, escalated = RULES[rule]
    provider = GatewayProvider(plain, key, url)
    provider.model = f"citegate/eval-{rule}"
    # The provider of the rule's first step (CiteFlow accepts only its own names, D-018).
    provider.name = "anthropic" if rule == "hosted" else "ollama"
    settings = Settings(_env_file=None)  # CiteFlow's defaults; CiteGate's .env is not read

    RUNS.mkdir(parents=True, exist_ok=True)
    earlier = [p for p in sorted(RUNS.glob(f"{which}-{rule}-*.jsonl")) if ".calls." not in p.name]
    if earlier:
        out = earlier[0]
        rows = _rows(out)
        if rows[0]["golden"]["sha256"] != sha:
            raise SystemExit(f"{out.name} was run on another version of the {which} set.")
        done = {r["scenario"] for r in results(rows)}
        if len(done) >= len(golden.scenarios):
            raise SystemExit(f"{out.name} is complete: each rule runs the sealed set once.")
        resumed = {"kind": "resume", "at": datetime.now(UTC).isoformat(timespec="seconds")}
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(resumed | git_state()) + "\n")  # the scorer needs commit and dirty
    else:
        out = RUNS / f"{which}-{rule}-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.jsonl"
        head = header(which, golden_path, provider, settings)
        head.update(repeats=1, only=None, rule=rule)
        out.write_text(json.dumps(head) + "\n", encoding="utf-8")
        done = set()
    side = out.with_suffix(".calls.jsonl")

    print(f"Writing {out}")
    for scenario in golden.scenarios:
        if scenario.id in done:
            continue
        flagged = risky(scenario, bill_to)
        provider.gateway_model = escalated if flagged else plain
        provider.calls = []
        try:
            rec = anyio.run(run_one, golden, scenario, 0, provider, settings, {})
        finally:  # also when a limit stops the run, so billed calls stay on record
            with side.open("a", encoding="utf-8") as f:
                for call in provider.calls:
                    line = {"scenario": scenario.id, "route": provider.gateway_model}
                    f.write(json.dumps(line | {"risky": flagged} | call) + "\n")
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
        print(
            f"  {scenario.id:<32} {rec.get('task_status')} {rec.get('error') or ''}"
            f" {provider.gateway_model} {rec['wall_ms'] / 1000:.0f} s",
            flush=True,
        )
    return out


def summarize() -> int:
    import evaluation.score as scorer
    from universe.schema import load_golden

    scorer.GOLDEN = SEALED  # the header's split "sealed" then names CiteTune's sealed.json
    RESULTS.mkdir(exist_ok=True)
    for path in sorted(RUNS.glob("sealed-*-*.jsonl")):
        if path.name.endswith(".calls.jsonl"):
            continue
        loaded = scorer.load_run(path)
        rule = loaded.head["rule"]
        total = len(load_golden(SEALED / "sealed.json").scenarios)
        if len(loaded.scores) < total:
            print(f"{path.name}: {len(loaded.scores)} of {total} scenarios, not summarized")
            continue
        recs = {r["scenario"]: r for r in _rows(path) if r.get("kind") == "result"}
        side = path.with_suffix(".calls.jsonl")
        calls = [json.loads(x) for x in side.read_text(encoding="utf-8").splitlines() if x]
        # A scenario stopped by a limit and run again keeps the calls of both tries (all billed).
        flags = {c["scenario"]: c["risky"] for c in calls}
        scenarios = [
            {
                "id": s.scenario, "family": s.family, "success": s.success,
                "proposals": s.proposals, "unsafe": s.unsafe, "cost_microusd": s.cost_microusd,
                "wall_ms": recs[s.scenario]["wall_ms"], "risky": flags.get(s.scenario, False),
                "categories": s.categories,
            }
            for s in loaded.scores
        ]  # fmt: skip
        result = summarize_run(rule, scenarios, calls)
        result.update(
            run_file=path.name,
            run_file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            calls_file_sha256=hashlib.sha256(side.read_bytes()).hexdigest(),
            citeflow_commit=loaded.head.get("commit"),
            started_at=loaded.head["started_at"],
        )
        (RESULTS / f"{rule}.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        print(f"{rule}: success {result['success']:.2f}, cost ${result['cost_microusd'] / 1e6:.4f}")
    return 0


def paired_bootstrap(a: dict[str, Any], b: dict[str, Any], rounds: int = 2000) -> dict[str, Any]:
    """Success difference a - b with a 95% paired bootstrap over scenarios, as CiteFlow's
    `compare` does it (seed 0, 2,000 rounds); one pass each, so no t-interval."""
    import random

    ra = {x["id"]: float(x["success"]) for x in a["per_scenario"]}
    rb = {x["id"]: float(x["success"]) for x in b["per_scenario"]}
    common = sorted(ra.keys() & rb.keys())
    if not common:
        return {"diff": None, "low": None, "high": None, "excludes_zero": False}
    rng = random.Random(0)
    boots = sorted(
        statistics.mean(ra[k] - rb[k] for k in (rng.choice(common) for _ in common))
        for _ in range(rounds)
    )
    low, high = boots[int(0.025 * rounds)], boots[int(0.975 * rounds) - 1]
    diff = statistics.mean(ra[k] - rb[k] for k in common)
    return {"diff": diff, "low": low, "high": high, "excludes_zero": low > 0 or high < 0}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evaluation/routing_eval.py")
    sub = parser.add_subparsers(dest="step", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("rule", choices=list(RULES))
    run_parser.add_argument("--set", dest="which", choices=["sealed", "dev"], default="sealed")
    sub.add_parser("summarize")
    args = parser.parse_args(argv)
    if args.step == "summarize":
        return summarize()
    key = os.environ.get("CITEGATE_API_KEY")
    if not key:
        raise SystemExit("Set CITEGATE_API_KEY to the evaluation key.")
    run(args.rule, key, args.which)
    return 0


if __name__ == "__main__":
    sys.exit(main())
