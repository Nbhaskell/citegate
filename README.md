# CiteGate

> **Work in progress.** This project is under construction and is not ready to use.

> **Demo data.** Every prompt, key name and request in tests, load tests and the evaluation is synthetic. No real personal or business data goes through this gateway.

CiteGate is an LLM gateway: one OpenAI-compatible endpoint between applications and model providers. For each request it checks the API key, applies a rate limit and a spending limit, looks in a cache, chooses a model with a routing rule, falls back to another model when the first one fails, and records cost, tokens and latency as a trace. A dashboard shows cost, latency and errors per key and per model. The cloud stack is built and removed with Terraform. The routing rules are evaluated with the agent from [CiteFlow](https://github.com/Nbhaskell/citeflow) and the fine-tuned model from [CiteTune](https://github.com/Nbhaskell/citetune).

**Hosted models are off unless `CITEGATE_ALLOW_HOSTED=true`, and every hosted call is checked against a spending limit before it is made.**

## Status

Phases 0 (repository and tooling), 1 (gateway core and providers), 2 (Postgres, keys and limits), 3 (cache, fallback, circuit breaker), 4 (observability), 5 (dashboard), 6 (cloud deployment), 7 (load tests) and 8 (routing evaluation) are done. The API answers `GET /api/status`, `GET /v1/models` and `POST /v1/chat/completions` (OpenAI shape, tool calls, no streaming). Every `/v1` request needs an API key (stored only as a hash) and passes a per-key rate limit. A routing rule, chosen by the `X-CiteGate-Tag` header, the request's `model` or the default rule, lists models in order; a model that fails, times out, gives an unusable answer or has an open circuit is passed over for the next one. The seeded rules are the local CiteTune model through Ollama with the fake provider as fallback (the default), the fake provider alone, and Claude Haiku 5.5, which is reachable only with `CITEGATE_ALLOW_HOSTED=true` and first reserves its maximum cost against the key's and the global daily budget. Repeated temperature-0 requests are answered from an exact-match cache at cost 0, and every routed request gets a ledger row with its attempts, tokens, cost and latency, with no prompt or response text. Each `/v1` request makes one OpenTelemetry trace (`gateway.request` with `auth`, `limits`, `cache`, one `provider.attempt` per step and `ledger`) and the metrics `citegate.requests`, `errors`, `latency`, `cost_microusd`, `cache_hits` and `fallbacks`, sent over OTLP/HTTP when `CITEGATE_OTLP_ENDPOINT` is set; `docker compose up -d` also starts a local collector on `127.0.0.1:4318`. Spans, metrics and logs hold no prompt or response text, which a canary test checks. A dashboard (React, Cite design system) behind one admin login (argon2 hash in `CITEGATE_ADMIN_PASSWORD_HASH`, made with `python -m citegate.db hash-password`) shows an overview of cost, latency and errors per model and key, the requests with the steps each one took, the keys (create, shown once, and revoke), the routing rules (edit) and load-test summaries. `python -m citegate.db seed-demo` adds labelled synthetic data for it. Locally the API listens on `127.0.0.1` only. One container image holds the API and the dashboard; Terraform makes the Cloud Run service, its secrets, a GitHub deploy identity (OIDC, no stored key) and a budget alert, and a manual GitHub Actions job deploys it (`docs/DEPLOY.md`). The cloud gateway reaches the local model on the home PC through a Cloudflare Tunnel that only its service token can pass. The cloud stack exists only during a cloud period and is then destroyed. Every `/v1` answer to a valid key has a `Server-Timing` header with the gateway's own time and the time in provider calls. k6 load tests (`python -m loadtest.run`, k6 fetched with `python -m tools.fetch_k6`) cover cache miss, cache hit, a failing provider and an over-limit key against the fake provider; `loadtest/report.md` has the results: locally the gateway adds 25 ms at p95, and on Cloud Run about 100 ms (the database calls), with a 7.2 s cold start. The routing evaluation (`evaluation/report.md`, synthetic data) ran CiteFlow's agent on CiteTune's 100-scenario sealed set through the gateway under four rules fixed beforehand (D-038): local with fallback reached task success 0.94 against 0.99 for Claude Haiku 5.5 alone, at no hosted cost against $0.32, with the gap almost all in prompt-injection scenarios; with the local model down, the same rule fell back to Haiku and reached 0.98. Phase 5 acceptance: the five screens were used in the browser on demo data, by mouse and keyboard, and Vitest covers the loading, empty and error states of each (`docs/DECISIONS.md` D-030). Phase 6 acceptance: on Cloud Run, a keyed request reached the local model through the tunnel, and with the tunnel stopped it fell back to Claude Haiku 5.5; `terraform destroy` then removed the stack (D-033). That fallback check made the only hosted call of Phase 6 ($0.000005); Phase 8's hosted calls cost $0.64. See `docs/IMPLEMENTATION_PLAN.md`.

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

Run one CiteFlow dev scenario through the gateway (the API must be running). CiteFlow is cloned at its pinned commit `a1c8997` (D-038) into `.tools\citeflow` with its own virtual environment, once:

```powershell
git clone https://github.com/Nbhaskell/citeflow .tools\citeflow; git -C .tools\citeflow checkout a1c8997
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
