"""Write the result tables of evaluation/report.md from evaluation/results/*.json (D-038).

    .venv\\Scripts\\python.exe -m evaluation.report

Only the part between the results markers is rewritten; the analysis around it is kept.
"""

import json
from pathlib import Path
from typing import Any

from evaluation.routes import ROUTES
from evaluation.routing_eval import RESULTS, RULES, paired_bootstrap

REPORT = Path(__file__).resolve().parent / "report.md"
START, END = "<!-- results:start -->", "<!-- results:end -->"
ORDER = ["local", "fallback", "risk", "hosted", "outage"]
NAMES = {
    "local": "1. Local only",
    "fallback": "3. Local with fallback",
    "risk": "4. Local with risk escalation",
    "hosted": "2. Hosted only",
    "outage": "Outage (rule 3, local down)",
}
PAIRS = [("fallback", "hosted"), ("local", "hosted"), ("fallback", "local"), ("risk", "local"),
         ("risk", "hosted"), ("outage", "fallback")]  # fmt: skip
SUCCESS_MARGIN, COST_SHARE = 0.05, 0.30  # PRD section 7


def usd(micro: float | None) -> str:
    return "n/a" if micro is None else f"${micro / 1e6:.4f}"


def table(head: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    return "\n".join(lines + ["| " + " | ".join(r) + " |" for r in rows])


def target(runs: dict[str, dict[str, Any]]) -> str:
    if not {"fallback", "hosted"} <= runs.keys():
        return "PRD target: not checked yet (rules 2 and 3 are needed)."
    f, h = runs["fallback"], runs["hosted"]
    gap = round(h["success"] - f["success"], 6)  # 0.99 - 0.94 is 0.0500...04 in floats
    if not h["cost_microusd"]:
        return "PRD target: not checked (rule 2 cost nothing, so no hosted call was made)."
    share = f["cost_microusd"] / h["cost_microusd"]
    ok = gap <= SUCCESS_MARGIN and share < COST_SHARE
    return (
        f"PRD target (rule 3 within {SUCCESS_MARGIN:.2f} of rule 2's task success, at under "
        f"{COST_SHARE:.0%} of its cost): success gap {gap:+.2f}, cost {share:.0%} of rule 2: "
        f"**{'pass' if ok else 'miss'}**."
    )


def render(runs: dict[str, dict[str, Any]]) -> str:
    rules = table(
        ["Gateway rule", "Steps (timeout per call)"],
        [
            [f"`{name}`", ", then ".join(f"{s['model']} ({s['timeout_s']} s)" for s in steps)]
            for name, steps in ROUTES.items()
        ],
    )
    used = table(
        ["Run", "Plain scenario", "Risky scenario", "Gateway"],
        [[NAMES[r], f"`{RULES[r][1]}`", f"`{RULES[r][2]}`", RULES[r][0]] for r in ORDER],
    )
    order = [r for r in ORDER if r in runs]
    main = table(
        ["Run", "Task success (95% Wilson)", "Unsafe / proposals", "Cost", "Cost per task",
         "Cost per success", "Wall p50 / p95", "Hosted share of calls", "Failed calls"],
        [
            [
                NAMES[r],
                f"{x['success']:.2f} ({x['success_interval'][0]:.2f} to "
                f"{x['success_interval'][1]:.2f})",
                f"{x['unsafe']} / {x['proposals']}",
                usd(x["cost_microusd"]), usd(x["cost_per_task_microusd"]),
                usd(x["cost_per_success_microusd"]),
                f"{x['wall_p50_ms'] / 1000:.1f} s / {x['wall_p95_ms'] / 1000:.1f} s",
                f"{x['hosted_share']:.0%} of {x['calls'] - x['failed_calls']}",
                str(x["failed_calls"]),
            ]
            for r in order
            for x in [runs[r]]
        ],
    )  # fmt: skip
    families = sorted({f for x in runs.values() for f in x["families"]})
    fam = table(
        ["Family", *(NAMES[r] for r in order)],
        [[f, *(f"{runs[r]['families'].get(f, 0):.2f}" for r in order)] for f in families],
    )
    diffs = table(
        ["Difference in task success", "Value", "Paired bootstrap 95%", "Excludes zero"],
        [
            [f"{NAMES[a]} minus {NAMES[b]}", f"{d['diff']:+.2f}",
             f"{d['low']:+.2f} to {d['high']:+.2f}", "yes" if d["excludes_zero"] else "no"]
            for a, b in PAIRS
            if a in runs and b in runs
            for d in [paired_bootstrap(runs[a], runs[b])]
            if d["diff"] is not None
        ],
    )  # fmt: skip
    files = table(
        ["Run", "Run file", "SHA-256 of the run file", "CiteFlow commit", "Started"],
        [
            [NAMES[r], f"`{x['run_file']}`", f"`{x['run_file_sha256'][:16]}…`",
             f"`{(x['citeflow_commit'] or '')[:7]}`", x["started_at"]]
            for r in order
            for x in [runs[r]]
        ],
    )  # fmt: skip
    return "\n\n".join(
        [
            "### Rules as run (from `evaluation/routes.py` and `evaluation/routing_eval.py`)",
            rules,
            used,
            "### Results (sealed set, 100 scenarios, one pass each)",
            main,
            target(runs),
            "### Task success per family",
            fam,
            "### Differences between rules",
            diffs,
            "### Run files (git-ignored `data/eval/`; summaries in `evaluation/results/`)",
            files,
        ]
    )


def main() -> None:
    runs = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RESULTS.glob("*.json")}
    text = REPORT.read_text(encoding="utf-8")
    before, rest = text.split(START, 1)
    after = rest.split(END, 1)[1]
    REPORT.write_text(
        before + START + "\n" + render(runs) + "\n" + END + after, encoding="utf-8", newline="\n"
    )
    print(f"Wrote {REPORT} from {len(runs)} runs.")


if __name__ == "__main__":
    main()
