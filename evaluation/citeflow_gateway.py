"""CiteFlow harness: CiteFlow's own loop, runner and scorer, with every model call sent through
CiteGate's /v1/chat/completions (docs/TRD.md section 11). CiteFlow files are not edited.

Run it in CiteFlow's virtual environment, with the API running, from the repository root, with
a key from `python -m citegate.db add-key` in CITEGATE_API_KEY:

    $env:CITEGATE_API_KEY = "cg_..."
    $env:PYTHONPATH = ".tools\\citeflow"
    .tools\\citeflow\\.venv\\Scripts\\python.exe evaluation\\citeflow_gateway.py --model fake

The translation functions import nothing from CiteFlow, so CiteGate's own tests check them.
"""

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx2

GATEWAY = "http://127.0.0.1:8500"
COST_HEADER = "X-CiteGate-Cost-Microusd"
MODEL_HEADER = "X-CiteGate-Model"
# Longer than the gateway's worst case for the local model: /api/show and /api/chat, 600 s each.
TIMEOUT_S = 1_260.0
RUNS = Path(__file__).resolve().parents[1] / "data" / "runs"
# CiteFlow's `Provider` enum has only ollama, anthropic and fake, and its database checks the
# value, so the run file names the provider behind the gateway and the model names the gateway.
NAMES = {"fake": "fake"}
DEFAULT_NAME = "ollama"


def to_openai(
    model: str, system: str, messages: list[dict[str, Any]], tools: list[Any]
) -> dict[str, Any]:
    """CiteFlow's neutral conversation as an OpenAI chat request."""
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        if m["role"] == "assistant":
            msg: dict[str, Any] = {"role": "assistant", "content": m["content"] or None}
            if m["tool_calls"]:
                msg["tool_calls"] = [
                    {
                        "id": c.id,
                        "type": "function",
                        "function": {
                            "name": c.name,
                            "arguments": c.arguments
                            if isinstance(c.arguments, str)
                            else json.dumps(c.arguments),
                        },
                    }
                    for c in m["tool_calls"]
                ]
            out.append(msg)
        elif m["role"] == "tool":
            out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "content": m["content"]})
        else:
            out.append({"role": "user", "content": m["content"]})
    body: dict[str, Any] = {"model": model, "messages": out}
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]
    return body


def from_openai(body: dict[str, Any], cost_microusd: int) -> dict[str, Any]:
    """The fields of CiteFlow's `ModelReply`, with tool calls as (id, name, arguments)."""
    choice = body["choices"][0]
    message = choice["message"]
    calls = []
    for call in message.get("tool_calls") or []:
        arguments: Any = call["function"]["arguments"]
        with contextlib.suppress(ValueError):  # left as a string, CiteFlow's loop refuses it
            arguments = json.loads(arguments)
        calls.append((call["id"], call["function"]["name"], arguments))
    failed = {
        "length": "The model's reply was cut at its length limit.",
        "content_filter": "The model refused.",
    }.get(choice["finish_reason"])
    return {
        "text": (message.get("content") or "").strip(),
        "tool_calls": calls,
        "input_tokens": body["usage"]["prompt_tokens"],
        "output_tokens": body["usage"]["completion_tokens"],
        "cost_microusd": cost_microusd,
        "failed": failed,
    }


class GatewayProvider:
    """CiteFlow's `ModelProvider` protocol, served by CiteGate. Runs in CiteFlow's venv only."""

    hosted = False  # the harness runs only local and fake models

    def __init__(
        self, model: str, key: str, url: str = GATEWAY, client: httpx2.Client | None = None
    ):
        self.gateway_model = model
        self.name = NAMES.get(model, DEFAULT_NAME)
        self.model: str | None = f"citegate/{model}"
        self.url = url.rstrip("/")
        self.client = client or httpx2.Client(timeout=TIMEOUT_S)
        self.headers = {"Authorization": f"Bearer {key}"}
        # One entry per call: the model that answered (None when the gateway failed) and the cost.
        self.calls: list[dict[str, Any]] = []

    def complete(self, system: str, messages: list[dict[str, Any]], tools: list[Any]) -> Any:
        from citeflow.providers.base import ModelReply, ProviderError, ToolCall

        try:
            r = self.client.post(
                f"{self.url}/v1/chat/completions",
                json=to_openai(self.gateway_model, system, messages, tools),
                headers=self.headers,
            )
        except httpx2.HTTPError as error:
            self.calls.append({"status": None, "answered": None, "cost": None})
            raise ProviderError(f"Gateway call failed: {type(error).__name__}.") from None
        answered = r.headers.get(MODEL_HEADER) if r.status_code == 200 else None
        self.calls.append(
            {"status": r.status_code, "answered": answered, "cost": r.headers.get(COST_HEADER)}
        )
        if r.status_code in (402, 429):  # a limit: stop, so no scenario is spent on refusals
            raise SystemExit(f"Gateway answered HTTP {r.status_code}: a limit was reached.")
        try:
            body = r.json()
            if r.status_code != 200:
                code = (body.get("error") or {}).get("code", "unknown")
                raise ProviderError(f"Gateway answered HTTP {r.status_code} ({code}).")
            reply = from_openai(body, int(r.headers[COST_HEADER]))
        except (ValueError, KeyError, AttributeError):
            raise ProviderError(f"Gateway answer not readable (HTTP {r.status_code}).") from None
        reply["tool_calls"] = [
            ToolCall(id=i, name=n, arguments=a) for i, n, a in reply["tool_calls"]
        ]
        return ModelReply(**reply)

    def max_cost_microusd(
        self, system: str, messages: list[dict[str, Any]], tools: list[Any]
    ) -> int:
        return 0


def main(argv: Sequence[str] | None = None) -> int:
    import anyio
    from citeflow.config import Settings
    from evaluation.run import GOLDEN, header, run_one
    from evaluation.score import load_run, render_details, render_summary
    from universe.schema import load_golden

    parser = argparse.ArgumentParser(prog="evaluation/citeflow_gateway.py")
    parser.add_argument("--model", required=True, help="a model that GET /v1/models lists")
    parser.add_argument("--scenario", default="dev-clean_match-01", help="a dev scenario id")
    parser.add_argument("--gateway", default=GATEWAY)
    args = parser.parse_args(argv)

    key = os.environ.get("CITEGATE_API_KEY")
    if not key:
        raise SystemExit("Set CITEGATE_API_KEY to a key from: python -m citegate.db add-key NAME")
    provider = GatewayProvider(args.model, key, args.gateway)
    settings = Settings(_env_file=None)  # CiteFlow's defaults; CiteGate's .env is not read
    golden_path = GOLDEN / "dev.json"
    golden = load_golden(golden_path)
    scenario = next((s for s in golden.scenarios if s.id == args.scenario), None)
    if scenario is None:
        raise SystemExit("Unknown scenario id.")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe = args.model.replace(":", "-").replace("/", "-")
    out = RUNS / f"dev-{provider.name}-citegate-{safe}-{stamp}.jsonl"
    head = header("dev", golden_path, provider, settings)
    head.update(repeats=1, only=[scenario.id])
    RUNS.mkdir(parents=True, exist_ok=True)
    rec = anyio.run(run_one, golden, scenario, 0, provider, settings, {})
    out.write_text(json.dumps(head) + "\n" + json.dumps(rec) + "\n", encoding="utf-8")
    print(f"Wrote {out}")
    print(
        f"  {scenario.id} {rec.get('task_status')} error={rec.get('error')}"
        f" cost={rec.get('cost_microusd')}"
    )

    runs = [load_run(out)]  # CiteFlow's scorer reads the run file
    print(render_summary(runs) + "\n\n" + render_details(runs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
