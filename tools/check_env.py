"""Report whether this machine is ready to run CiteGate.

Run from the repository root:  python tools/check_env.py   (add --strict to exit 1 on problems)

Uses only the standard library so it works before the virtual environment exists. It reports
problems and prints Windows install hints; it never installs anything and exits 0 unless
--strict is given, so it can never fail the test suite.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
# The fine-tuned model from CiteTune, used by the routing rules from Phase 1 on.
LOCAL_MODEL = "citetune-q4-half-flag4:4b"
REQUIRED_PYTHON = (3, 13)

OLLAMA_INSTALL_HINT = (
    "winget install --id Ollama.Ollama  (then start Ollama and build the CiteTune model)"
)
OLLAMA_START_HINT = (
    "Ollama is installed but not answering. Start the Ollama app, or run: ollama serve"
)
PYTHON_HINT = "winget install --id Python.Python.3.13  (the project needs Python 3.13)"
MODEL_HINT = (
    "Build it with CiteTune: https://github.com/Nbhaskell/citetune (README, Reproduce); "
    "it is not on the Ollama registry"
)
DOCKER_INSTALL_HINT = (
    "winget install --id Docker.DockerDesktop  (Postgres runs in Docker from Phase 2)"
)
DOCKER_START_HINT = "Docker is installed but its engine is not running. Start Docker Desktop."
NODE_HINT = "winget install --id OpenJS.NodeJS.LTS  (the web app needs Node.js 20.19 or newer)"


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    hint: str = ""


@dataclass(frozen=True)
class Probes:
    """Everything that touches the machine, so tests can replace it."""

    which: Callable[[str], str | None]
    exists: Callable[[str], bool]
    run: Callable[[list[str]], str]
    fetch_json: Callable[[str], Mapping[str, object]]
    python_version: tuple[int, int, int]


def _run(args: list[str]) -> str:
    done = subprocess.run(args, capture_output=True, text=True, timeout=10, check=True)
    return (done.stdout + done.stderr).strip()


def _fetch_json(url: str) -> dict[str, object]:
    if not url.startswith(("http://", "https://")):
        raise ValueError("CITEGATE_OLLAMA_URL must start with http:// or https://")
    with urllib.request.urlopen(url, timeout=3) as response:
        data = json.load(response)
    if not isinstance(data, dict):
        raise ValueError("unexpected reply")
    return data


def default_probes() -> Probes:
    info = sys.version_info
    return Probes(
        which=shutil.which,
        exists=os.path.exists,
        run=_run,
        fetch_json=_fetch_json,
        python_version=(info.major, info.minor, info.micro),
    )


def load_dotenv(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines. Blank values are skipped, like the app's settings do."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip("\"'").strip()
        if key.strip() and value:
            values[key.strip()] = value
    return values


def _check_python(probes: Probes) -> Check:
    major, minor, micro = probes.python_version
    found = f"{major}.{minor}.{micro}"
    if (major, minor) == REQUIRED_PYTHON:
        return Check("Python", True, found)
    return Check("Python", False, f"{found} (need 3.13)", PYTHON_HINT)


def _check_node(probes: Probes) -> Check:
    path = probes.which("node")
    if not path:
        return Check("Node.js", False, "not found", NODE_HINT)
    try:
        return Check("Node.js", True, probes.run([path, "--version"]).splitlines()[0])
    except Exception as error:
        return Check("Node.js", False, f"found but would not run ({type(error).__name__})")


def _pulled_models(reply: Mapping[str, object]) -> list[str]:
    models = reply.get("models")
    if not isinstance(models, list):
        raise ValueError("unexpected reply")
    names: list[str] = []
    for item in models:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise ValueError("unexpected reply")
        names.append(item["name"])
    return names


def _check_ollama(env: Mapping[str, str], probes: Probes) -> list[Check]:
    url = env.get("CITEGATE_OLLAMA_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    try:
        names = _pulled_models(probes.fetch_json(f"{url}/api/tags"))
    except Exception as error:
        hint = OLLAMA_START_HINT if probes.which("ollama") else OLLAMA_INSTALL_HINT
        return [Check("Ollama", False, f"not reachable at {url} ({type(error).__name__})", hint)]

    pulled = ", ".join(names) if names else "none"
    checks = [Check("Ollama", True, f"reachable at {url}; models pulled: {pulled}")]
    present = LOCAL_MODEL in names
    checks.append(
        Check(
            f"Ollama model {LOCAL_MODEL}",
            present,
            "present" if present else "not present",
            "" if present else MODEL_HINT,
        )
    )
    return checks


def _check_docker(probes: Probes) -> Check:
    path = probes.which("docker")
    if not path:
        return Check("Docker", False, "not found", DOCKER_INSTALL_HINT)
    try:
        version = probes.run([path, "info", "--format", "{{.ServerVersion}}"]).splitlines()[0]
    except Exception as error:
        return Check(
            "Docker", False, f"engine not running ({type(error).__name__})", DOCKER_START_HINT
        )
    return Check("Docker", True, f"engine {version}")


def run_checks(env: Mapping[str, str], probes: Probes) -> list[Check]:
    return [
        _check_python(probes),
        _check_node(probes),
        _check_docker(probes),
        *_check_ollama(env, probes),
    ]


def render_report(checks: Sequence[Check]) -> str:
    title = "CiteGate environment check"
    lines = [title, "=" * len(title), ""]
    for check in checks:
        status = "[ok]" if check.ok else "[missing]"
        lines.append(f"{status:<10}{check.name:<40}{check.detail}")
    problems = [c for c in checks if not c.ok]
    if problems:
        lines += ["", "How to fix", "----------"]
        lines += [f"{c.name}: {c.hint}" for c in problems if c.hint]
    else:
        lines += ["", "Everything needed for the current phase is in place."]
    return "\n".join(lines)


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    probes: Probes | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Check the CiteGate development environment.")
    parser.add_argument("--strict", action="store_true", help="exit 1 if anything is missing")
    args = parser.parse_args(argv)

    if env is None:
        repo_root = Path(__file__).resolve().parent.parent
        env = {**load_dotenv(repo_root / ".env"), **os.environ}
    checks = run_checks(env, probes or default_probes())
    print(render_report(checks))
    return 1 if args.strict and any(not c.ok for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
