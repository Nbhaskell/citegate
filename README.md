# CiteGate

> **Work in progress.** This project is under construction and is not ready to use.

> **Demo data.** Every prompt, key name and request in tests, load tests and the evaluation is synthetic. No real personal or business data goes through this gateway.

CiteGate is an LLM gateway: one OpenAI-compatible endpoint between applications and model providers. For each request it checks the API key, applies a rate limit and a spending limit, looks in a cache, chooses a model with a routing rule, falls back to another model when the first one fails, and records cost, tokens and latency as a trace. A dashboard shows cost, latency and errors per key and per model. The cloud stack is built and removed with Terraform. The routing rules are evaluated with the agent from [CiteFlow](https://github.com/Nbhaskell/citeflow) and the fine-tuned model from [CiteTune](https://github.com/Nbhaskell/citetune).

**Hosted models are off unless `CITEGATE_ALLOW_HOSTED=true`, and every hosted call is checked against a spending limit before it is made.**

## Status

Phases 0 (repository and tooling), 1 (gateway core and providers) and 2 (Postgres, keys and limits) are done. The API answers `GET /api/status`, `GET /v1/models` and `POST /v1/chat/completions` (OpenAI shape, tool calls, no streaming) on one fixed route: the local CiteTune model through Ollama, the fake provider, or Claude Haiku 5.5, which is reachable only with `CITEGATE_ALLOW_HOSTED=true`. Every `/v1` request needs an API key (stored only as a hash) and passes a per-key rate limit; a hosted call first reserves its maximum cost against the key's and the global daily budget. The API listens on `127.0.0.1` only. Cache, fallback, tracing, dashboard and cloud deployment are built in Phases 3 to 9. Phase 2 acceptance: tests prove 401, 429 and 402, no hosted call after a budget is used up, and no overspend under parallel requests (`docs/DECISIONS.md` D-024). No hosted call has been made. See `docs/IMPLEMENTATION_PLAN.md`.

## Run it (Windows, PowerShell)

Needs Python 3.13, Node.js 20.19 or newer and Docker (Postgres). The local model also needs Ollama with the CiteTune model; the environment check reports what is missing.

Set up once, from the repository root:

```powershell
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
npm --prefix web ci
Copy-Item .env.example .env
git config core.hooksPath .githooks
.venv\Scripts\python.exe tools\secret_scan.py --fetch
```

Start Postgres (port 5433), set `CITEGATE_DATABASE_URL=postgresql://citegate:citegate-local@127.0.0.1:5433/citegate` in `.env`, and apply the migrations:

```powershell
docker compose up -d
.venv\Scripts\python.exe -m citegate.db migrate
```

Create an API key. It is printed once and stored only as a hash; `--daily-usd` is the key's hosted spending limit per UTC day:

```powershell
.venv\Scripts\python.exe -m citegate.db add-key demo-app --rate 60 --daily-usd 0.10
```

Revoke it with `.venv\Scripts\python.exe -m citegate.db revoke-key demo-app`.

Start the API (http://127.0.0.1:8500/api/status):

```powershell
.venv\Scripts\python.exe -m citegate
```

Start the web app in a second terminal (http://127.0.0.1:5178):

```powershell
npm --prefix web run dev
```

Check the machine:

```powershell
.venv\Scripts\python.exe tools\check_env.py
```

Run the checks (the database tests need `docker compose up -d`; without it they are skipped):

```powershell
.venv\Scripts\pytest
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\mypy
npm --prefix web run lint
npm --prefix web run typecheck
npm --prefix web test
```

Run one CiteFlow dev scenario through the gateway (the API must be running). CiteFlow is cloned at its pinned tag into `.tools\citeflow` with its own virtual environment, once:

```powershell
git clone --branch v0.9-deploy-ready https://github.com/Nbhaskell/citeflow .tools\citeflow
```

```powershell
py -3.13 -m venv .tools\citeflow\.venv; .tools\citeflow\.venv\Scripts\python.exe -m pip install -r .tools\citeflow\requirements.txt
```

Then run a scenario on the fake provider or the local model (`--model citetune-q4-half-flag4:4b`), with an API key in `CITEGATE_API_KEY`. The run file goes to `data\runs\` and CiteFlow's scorer prints its report:

```powershell
$env:CITEGATE_API_KEY = "cg_..."; $env:PYTHONPATH = ".tools\citeflow"; .tools\citeflow\.venv\Scripts\python.exe evaluation\citeflow_gateway.py --model fake
```

After an API change, regenerate the web types:

```powershell
.venv\Scripts\python.exe -m tools.export_openapi
npm --prefix web run gen:api
```

## Documentation

Planning documents are in `docs/`. Start with `docs/PRD.md`, then `docs/TRD.md`. Decisions the plans do not cover are in `docs/DECISIONS.md`; risks, assumptions, issues and dependencies are in `docs/RAID.md`.

## License

MIT. See `LICENSE`.
