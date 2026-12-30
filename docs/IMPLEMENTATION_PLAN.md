# Implementation Plan: CiteGate

Version: 0.1 (draft for review). Read with `docs/PRD.md` and `docs/TRD.md`.

Each phase ends with its acceptance check, a code review of the phase's changes, and a recorded acceptance in `docs/DECISIONS.md`. Phases 0 to 5 run locally at no cost. The cloud is used only in Phases 6, 7 (cloud part) and 9, and is removed at the end.

## Phase 0: Repository and tooling

Tasks
1. Repository structure, MIT license, `.gitignore`, `.gitattributes`, `.env.example`, README, `docs/DECISIONS.md`, `docs/RAID.md`.
2. Python 3.13 virtual environment with pinned requirements; ruff, mypy (strict), pytest.
3. API skeleton: `create_app(settings)`, `GET /api/status` (null for parts not built), `CITEGATE_ALLOW_HOSTED` off by default.
4. Web skeleton: Vite, React, TypeScript, Vitest; status page with the demo-data label; API types from OpenAPI.
5. `tools/check_env.py`: Python, Node, Docker, Ollama and the CiteTune model.
6. Commit guards: personal-information check and gitleaks (pre-commit and commit-msg hooks).
7. CI: lint, types, tests, personal-information check, secret scan of the full history, API types diff.
8. Private GitHub repository.

Acceptance: tests, lint and types pass locally and in CI; `/api/status` answers; the web page shows it; the environment check prints its report; the hooks refuse a commit with a fake email, a fake token, an attribution line and first-person wording.

## Phase 1: Gateway core and providers

Tasks
1. OpenAI-compatible request and response models, including tools and tool calls; one error shape with a request id.
2. Fake, Ollama and Anthropic providers, with translation both ways; prices table; hosted calls refused unless allowed.
3. `POST /v1/chat/completions` and `GET /v1/models` with one fixed route (no keys yet; local only).
4. CiteFlow harness provider: implements CiteFlow's `ModelProvider` by calling the gateway; CiteFlow pinned at its tag in `.tools/` with its own virtual environment.

Acceptance: one CiteFlow dev scenario runs end to end through the gateway on the local model and on the fake provider, and CiteFlow's scorer reads the run file (cost included); translation tests cover tool calls both ways.

## Phase 2: Postgres, keys and limits

Tasks
1. Postgres in Docker Compose; migrations; `python -m citegate.db migrate`.
2. API keys: create (shown once), hash, revoke; CLI `python -m citegate.db add-key NAME`.
3. Rate limit per key (429 with `Retry-After`).
4. Spending budget per key and global: reserve before a hosted call, settle after it (402 when not enough).

Acceptance: tests prove 401, 429 and 402; no hosted call is made after a budget is used up; concurrent requests cannot spend past a budget (a test with parallel requests).

## Phase 3: Cache, retries, fallback, circuit breaker

Tasks
1. Exact-match cache with TTL (temperature 0 only).
2. Routing rules in Postgres; the `X-CiteGate-Tag` header; a default rule.
3. Timeouts, fallback to the next model, response validation, circuit breaker per provider.

Acceptance: with Ollama stopped in the middle of a run, requests go to the next model and the ledger shows both attempts; a repeated temperature-0 request is a cache hit with cost 0; the circuit opens and closes as tested.

## Phase 4: Observability

Tasks
1. OpenTelemetry traces and metrics (TRD section 7); a local collector in Docker Compose.
2. Usage ledger for every request.
3. Canary test: no request text in spans or logs.
4. Grafana Cloud (or the chosen receiver) connected and checked with real traces. Deferred to after v1 (D-043).

Acceptance: each request has one trace with its step times; the ledger totals match the metrics; the canary test passes.

## Phase 5: Dashboard

Tasks
1. Admin login (argon2, signed cookie, rate limit) and the admin API.
2. Screens: Overview, Requests with trace detail, Keys, Routes, Load tests. Cite design system; demo-data label; works by keyboard.

Acceptance: the five screens work on demo data in the browser; Vitest covers loading, empty and error states.

## Phase 6: Cloud deployment

Tasks
1. Check current prices and free tiers (Cloud Run, serverless Postgres, Grafana Cloud) and record them; choose the Postgres provider.
2. Terraform: bootstrap state bucket; Artifact Registry, Cloud Run, service account, Secret Manager, Workload Identity Federation, budget alert.
3. GitHub Actions deploy job with OIDC.
4. Cloudflare Tunnel and Access service token to the home PC's Ollama.
5. `docs/DEPLOY.md`: bootstrap, apply, deploy, check, destroy.

Acceptance: `terraform apply` and the deploy job make a working public URL; a key-authenticated request reaches the local model through the tunnel and falls back to Claude Haiku when the PC is off; `terraform destroy` removes everything, and the billing report shows no running resource.

## Phase 7: Load tests and SLOs

Tasks
1. k6 fetched into `.tools/` with a pinned SHA-256; scenarios for cache miss, cache hit, over-limit key and a failing provider.
2. Runs locally and on Cloud Run, including a cold start from zero.
3. Load-test report against the targets; Cloud Run concurrency and max instances chosen from it.

Acceptance: `loadtest/report.md` with p50, p95, p99, error rate, gateway overhead and cold-start time, and a pass or miss for each target.

## Phase 8: Routing evaluation with CiteFlow

Tasks
1. Decide the source of the risk signal (PRD open question 3) and write the four rules down in `docs/DECISIONS.md` before any run.
2. Rebuild CiteTune's sealed set and check its SHA-256.
3. One pass per rule through the gateway; one outage run of the fallback rule.
4. Report: task success with intervals, unsafe proposals, cost per task and per success, latency, fallback rate, per family; error analysis; limits.

Acceptance: `evaluation/report.md` matches the run files; the rules in the report match the ones recorded before the runs.

## Phase 9: Case study and publishing

Tasks
1. README case study: question, method, results, what did not work, limits, cost of the project.
2. A short recorded walkthrough of the dashboard during a cloud period.
3. Pre-publish checklist.
4. Cloud stack destroyed; final check of the billing report.

Acceptance: the checklist passes; a reader can rebuild the local stack and run the routing-evaluation harness on CiteFlow's public dev set from the README, and can check the sealed-set numbers against the committed summaries and SHA-256 values (D-040).

## After v1

- Streaming responses.
- Redis for limits and cache when more than a few instances run.
- A semantic cache, measured for wrong answers.
- An external trace receiver: Grafana Cloud first (D-043), Langfuse as a second one.
