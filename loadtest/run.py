"""Run the k6 load test against a CiteGate URL and write loadtest/report.md (Phase 7).

  python -m loadtest.run --target local --url http://127.0.0.1:8500
  python -m loadtest.run --target cloud --url https://... --cold-start

The API must be running and CITEGATE_DATABASE_URL (from .env or the environment) must point at
its database: the runner makes two keys for the run (revoked at the end) and the rule
`loadtest-failover` (fake-fail, then fake), and stores one load_tests row per scenario.
--cold-start first times one request, for a service that has had no instance for 20 minutes.
Prompts are synthetic. k6 comes from `python -m tools.fetch_k6`.
"""

import argparse
import asyncio
import json
import os
import subprocess
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg
import httpx2

from citegate.auth.keys import create_key, revoke_key
from citegate.config import Settings
from tools.fetch_k6 import binary_path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
REPORT = HERE / "report.md"
SCENARIOS = ["cache_miss", "cache_hit", "failing_provider", "over_limit"]
# PRD section 7: gateway overhead p95 (cache miss, fake provider) and error rate.
OVERHEAD_P95_MS = {"local": 50.0, "cloud": 100.0}
MAX_ERROR_RATE = 0.01
FAILOVER = json.dumps(
    [
        {"provider": "fake", "model": "fake-fail", "timeout_s": 5},
        {"provider": "fake", "model": "fake", "timeout_s": 5},
    ]
)


def summarize(metrics: dict[str, Any], name: str) -> dict[str, Any]:
    """One scenario's numbers from k6's summary metrics. Times in ms."""
    errors = metrics[f"errors_{name}"]["values"]
    latency = metrics.get(f"latency_{name}", {}).get("values", {})
    overhead = metrics.get(f"overhead_{name}", {}).get("values", {})
    return {
        "requests": errors["passes"] + errors["fails"],
        "error_rate": errors["rate"],
        "limited": metrics[f"limited_{name}"]["values"]["count"],
        "p50_ms": latency.get("p(50)", 0.0),
        "p95_ms": latency.get("p(95)", 0.0),
        "p99_ms": latency.get("p(99)", 0.0),
        "overhead_p50_ms": overhead.get("p(50)"),
        "overhead_p95_ms": overhead.get("p(95)"),
    }


def verdicts(run: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(target, measured, pass or miss) for each PRD target this run can show."""
    limit = OVERHEAD_P95_MS[run["target"]]
    miss = run["scenarios"]["cache_miss"]["overhead_p95_ms"]  # None: no request got 200
    rows = [
        (
            f"Gateway overhead p95, cache miss: under {limit:.0f} ms",
            "no data" if miss is None else f"{miss:.1f} ms",
            "pass" if miss is not None and miss < limit else "miss",
        )
    ]
    for name, s in run["scenarios"].items():
        rows.append(
            (
                f"Error rate, {name}: under 1% (429s apart)",
                f"{s['error_rate']:.2%} ({s['limited']} 429s)",
                "pass" if s["error_rate"] < MAX_ERROR_RATE else "miss",
            )
        )
    return rows


def render(runs: list[dict[str, Any]]) -> str:
    """The generated part of report.md: one table per run, newest first."""
    out = []
    for run in sorted(runs, key=lambda r: r["run_at"], reverse=True):
        out.append(
            f"### {run['target']}, {run['run_at'][:16].replace('T', ' ')} UTC"
            f" ({run['vus']} VUs, {run['seconds']} s per scenario)\n"
        )
        out.append(
            "| Scenario | Requests | Errors | 429s | p50 ms | p95 ms | p99 ms"
            " | Overhead p50 ms | Overhead p95 ms |\n|---|---|---|---|---|---|---|---|---|"
        )
        for name, s in run["scenarios"].items():
            o50, o95 = s["overhead_p50_ms"], s["overhead_p95_ms"]
            out.append(
                f"| {name} | {s['requests']} | {s['error_rate']:.2%} | {s['limited']}"
                f" | {s['p50_ms']:.1f} | {s['p95_ms']:.1f} | {s['p99_ms']:.1f}"
                f" | {'-' if o50 is None else f'{o50:.1f}'}"
                f" | {'-' if o95 is None else f'{o95:.1f}'} |"
            )
        if run.get("cold_start_ms") is not None:
            out.append(
                f"\nCold start (first request after no instance): {run['cold_start_ms']:.0f} ms;"
                f" the next request: {run['warm_ms']:.0f} ms."
            )
        out.append("\n| Target | Measured | Result |\n|---|---|---|")
        out += [f"| {t} | {m} | {v} |" for t, m, v in verdicts(run)]
        out.append("")
    return "\n".join(out)


def write_report(runs: list[dict[str, Any]]) -> None:
    start, end = "<!-- results:start -->", "<!-- results:end -->"
    text = REPORT.read_text(encoding="utf-8")
    head, _, rest = text.partition(start)
    _, _, tail = rest.partition(end)
    REPORT.write_text(f"{head}{start}\n{render(runs)}\n{end}{tail}", encoding="utf-8", newline="\n")


def time_request(url: str, key: str) -> float:
    started = time.perf_counter()
    r = httpx2.post(
        f"{url}/v1/chat/completions",
        headers={"Authorization": f"Bearer {key}", "X-CiteGate-Tag": "fake"},
        json={"model": "fake", "messages": [{"role": "user", "content": f"Cold {time.time()}"}]},
        timeout=120,
    )
    r.raise_for_status()
    return (time.perf_counter() - started) * 1000


async def main(args: argparse.Namespace) -> None:
    db = Settings().database_url
    if db is None:
        raise SystemExit("Set CITEGATE_DATABASE_URL to the API's database.")
    stamp = datetime.now(UTC)
    tag = stamp.strftime("%Y%m%d%H%M%S")
    names = (f"loadtest-{tag}", f"loadtest-limited-{tag}")
    conn = await asyncpg.connect(db.get_secret_value())
    try:
        await measure(conn, args, stamp, tag, names)
    finally:
        await conn.close()


async def measure(
    conn: asyncpg.Connection,
    args: argparse.Namespace,
    stamp: datetime,
    tag: str,
    names: tuple[str, str],
) -> None:
    try:
        key = await create_key(conn, names[0], 1_000_000, 0)
        limited = await create_key(conn, names[1], 60, 0)
        await conn.execute(
            "INSERT INTO routes (name, steps, cache_ttl_s) VALUES ('loadtest-failover', $1, 0)"
            " ON CONFLICT (name) DO UPDATE SET steps = EXCLUDED.steps, cache_ttl_s = 0",
            FAILOVER,
        )
        run: dict[str, Any] = {
            "target": args.target, "run_at": stamp.isoformat(), "vus": args.vus,
            "seconds": args.seconds, "cold_start_ms": None, "warm_ms": None,
        }  # fmt: skip
        if args.cold_start:
            run["cold_start_ms"] = time_request(args.url, key)
            run["warm_ms"] = time_request(args.url, key)
        # k6's raw output goes to a temporary file: results/ holds only run summaries.
        raw = Path(tempfile.gettempdir()) / f"citegate-k6-{tag}.json"
        env = {"CG_URL": args.url, "CG_KEY": key, "CG_LIMITED_KEY": limited, "CG_OUT": str(raw),
               "CG_VUS": str(args.vus), "CG_SECONDS": str(args.seconds)}  # fmt: skip
        subprocess.run(
            [str(binary_path()), "run", "--quiet", str(HERE / "gateway.js")],
            env={**os.environ, **env},
            check=True,
        )
    finally:
        for name in names:
            await revoke_key(conn, name)
    metrics = json.loads(raw.read_text(encoding="utf-8"))
    raw.unlink()  # only the summary below is kept
    run["scenarios"] = {name: summarize(metrics, name) for name in SCENARIOS}
    for name, s in run["scenarios"].items():
        await conn.execute(
            "INSERT INTO load_tests (name, target, run_at, duration_s, requests, error_rate,"
            " p50_ms, p95_ms, p99_ms, overhead_p50_ms) VALUES"
            " ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)",
            name, args.target, stamp, args.seconds, s["requests"], s["error_rate"],
            s["p50_ms"], s["p95_ms"], s["p99_ms"], s["overhead_p50_ms"],
        )  # fmt: skip
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / f"{args.target}-{tag}.json").write_text(
        json.dumps(run, indent=2) + "\n", newline="\n"
    )
    runs = [json.loads(p.read_text()) for p in sorted(RESULTS.glob("*.json"))]
    write_report(runs)
    print("\n".join(f"{t}: {m} -> {v}" for t, m, v in verdicts(run)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", choices=["local", "cloud"], required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--vus", type=int, default=10)
    parser.add_argument("--seconds", type=int, default=30)
    parser.add_argument("--cold-start", action="store_true")
    asyncio.run(main(parser.parse_args()))
