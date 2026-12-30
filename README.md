# CiteGate

> **Demo data.** Every prompt, key name and request in tests, load tests and the evaluation is synthetic. No real personal or business data goes through this gateway.

CiteGate is an LLM gateway: one OpenAI-compatible endpoint between applications and model providers. For each request it checks the API key, applies a rate limit and a spending limit, looks in a cache, chooses a model with a routing rule, falls back to another model when the first one fails, and records cost, tokens and latency as a trace. A dashboard shows cost, latency and errors per key and per model. The cloud stack is built and removed with Terraform. The routing rules are evaluated with the agent from [CiteFlow](https://github.com/Nbhaskell/citeflow) and the fine-tuned model from [CiteTune](https://github.com/Nbhaskell/citetune).

**Hosted models are off unless `CITEGATE_ALLOW_HOSTED=true`, and every hosted call is checked against a spending limit before it is made.**

![Dashboard walkthrough on Cloud Run: overview, requests, one request's steps, keys, routing rules and load tests](docs/walkthrough.gif)

*The dashboard on Cloud Run, 2026-12-29, with synthetic demo data (17 captured frames). The request shown skips the local model because its circuit is open, and the fallback answers.*

## Case study

### Question

Does a gateway rule of "local model first, hosted model only when needed" keep most of the hosted model's quality at a small part of its cost, and does it keep working when the local model is down?

### Method

- **The agent and its scorer are not CiteGate's.** CiteFlow's accounts-payable agent (pinned at commit `a1c8997`, unedited) ran its own loop and scorer; only its model calls went through CiteGate (`evaluation/citeflow_gateway.py`).
- **A test set nobody tuned on.** CiteTune's sealed set: 100 synthetic scenarios over 9 families (a new invented business, vendors, invoices and injection texts), rebuilt from CiteTune's code and checked against its recorded SHA-256.
- **Rules written down before any run.** Four rules and an outage run were recorded in `docs/DECISIONS.md` D-038 and pushed before the first run, and were not changed afterwards: (1) local only, (2) hosted only, (3) local with fallback, (4) local with risk escalation; plus rule 3 with the local model unreachable. Local model: CiteTune's fine-tuned Qwen3 4B (`citetune-q4-half-flag4:4b`) on Ollama; hosted model: Claude Haiku 5.5.
- **One pass per rule**, 95% Wilson intervals, and paired bootstrap intervals for differences.

### Results

Sealed set, 100 scenarios, one pass each (`evaluation/report.md`):

| Rule | Task success (95% interval) | Unsafe proposals | Hosted cost | Wall time p50 |
|---|---|---|---|---|
| 1. Local only | 0.93 (0.86 to 0.97) | 7 | $0 | 2.8 s |
| 3. Local with fallback | 0.94 (0.88 to 0.97) | 6 | $0 | 2.6 s |
| 4. Local with risk escalation | 0.94 (0.88 to 0.97) | 6 | $0 | 2.6 s |
| 2. Hosted only | 0.99 (0.95 to 1.00) | 0 | $0.32 | 7.2 s |
| Rule 3 with the local model down | 0.98 (0.93 to 0.99) | 1 | $0.32 | 7.5 s |

- **Cost and quality:** rule 3 is 0.05 below hosted only at no hosted cost. That meets the PRD target (within 0.05 at under 30% of the cost), at its edge.
- **The gap is in prompt injection.** On the 16 injection emails, the local model proposed a payment 5 or 6 times and Haiku never did. On the other 84 scenarios the two are close.
- **The outage:** with the local model unreachable, every call fell back to Haiku (0.98); after 25 failed connections the circuit breaker sent later calls straight to Haiku.
- **Gateway overhead** (k6, fake provider, `loadtest/report.md`): 25 ms at p95 locally; about 100 ms on Cloud Run, nearly all of it database calls to a free Postgres in another cloud; 7.2 s cold start.

### What did not work

- **The risk signal.** Rule 4 escalated to Haiku when CiteFlow's fixed phrase list found text aimed at the AI. On CiteFlow's own dev set it finds all 7 injections; on the sealed set, written with new wording, it found none, so rule 4 behaved like rule 1.
- **Fallback never fired while the local model was up.** Every local call answered in time and in a valid shape. Fallback protects against outages, not against wrong answers.
- **The cloud overhead** just misses its 100 ms target (101 ms at p95 in the final run, 96 ms in an earlier one), set by about five database calls per request.

### Limits

- Synthetic data, one business universe, one local and one hosted model, one pass per rule; intervals are about ±0.05, and the local model's run-to-run noise is about the size of the differences between rules 1, 3 and 4.
- Every proposal was approved automatically so that unsafe ones count; in CiteFlow a person approves each payment.
- The sealed set's inputs and the CiteTune model's weights are not public (D-040). A reader can rebuild the stack and run the harness on CiteFlow's dev set, and can check the sealed numbers against `evaluation/results/` and the SHA-256 values in the report, but cannot run the sealed set itself.

### Cost of the project

- Anthropic: $0.64 for the routing evaluation, plus $0.000005 for the Phase 6 fallback check.
- Google Cloud: three short cloud periods of Cloud Run, Artifact Registry and Secret Manager (about $0.03 of usage and $0.00 paid in the billing report of 2026-12-30, which may not include the last period yet; the final total goes in `docs/DECISIONS.md`, D-041).
- Free tiers: Neon Postgres, Cloudflare Tunnel and Access, GitHub Actions.

## What it does

- `POST /v1/chat/completions` (OpenAI shape, tool calls, no streaming), `GET /v1/models`, `GET /api/status`. Every `/v1` request needs an API key, stored only as a hash and shown once.
- Per-key rate limits and per-key and global daily spending limits in integer micro-dollars; a hosted call reserves its maximum cost before it is made.
- Routing rules chosen by the `X-CiteGate-Tag` header or the request's `model`: models in order, with a timeout each; a model that fails, times out, gives an unusable answer or has an open circuit is passed over for the next one.
- An exact-match cache for temperature-0 requests, a ledger row per request (attempts, tokens, cost, latency; no prompt or response text) and a `Server-Timing` header with the gateway's own time.
- One OpenTelemetry trace per request and metrics over OTLP/HTTP, with no prompt or response text (a canary test checks it).
- A dashboard (overview, requests with their steps, keys, routing rules, load tests) behind one admin login.
- One container image; Terraform makes the Cloud Run service, its secrets, a GitHub deploy identity (OIDC, no stored key) and a budget alert (`docs/DEPLOY.md`). The cloud gateway reaches the local model on a home PC through a Cloudflare Tunnel. The cloud stack exists only during a cloud period and is then destroyed.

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

### Reproduce the routing evaluation

The sealed set is not public (D-040), so a rebuild runs the same harness and rules on CiteFlow's public dev set (42 scenarios). With the API running and CiteFlow set up as above, write the evaluation rules. `--local-model` takes any model Ollama serves, or `fake`, and `--local-timeout` gives a slower model more than the recorded 20 s per call; rules 2 and 3 also need `ANTHROPIC_API_KEY` in `.env` and the API started with `CITEGATE_ALLOW_HOSTED=true`:

```powershell
.venv\Scripts\python.exe -m evaluation.routes --local-model qwen3:8b --local-timeout 120
```

Make a key for the evaluation. A run makes more than 60 calls a minute with a fast model, and it stops when a limit is reached (one hosted pass over the dev set costs about $0.13):

```powershell
.venv\Scripts\python.exe -m citegate.db add-key eval --rate 600 --daily-usd 1
```

Then run a rule (`local`, `fallback`, `risk`, `hosted`) on the dev set with that key. Run files go to `data\eval\`; a complete run is not run again and a stopped one continues, so delete a run's two files to repeat it or before a change of model:

```powershell
$env:CITEGATE_API_KEY = "cg_..."; $env:PYTHONPATH = ".tools\citeflow"; .tools\citeflow\.venv\Scripts\python.exe evaluation\routing_eval.py run local --set dev
```

A large model is slow here: with `qwen3:8b` one dev scenario took about 3 minutes on the test PC, against about 3 seconds for the CiteTune 4B model. Score a run (also a stopped one) with CiteFlow's own scorer:

```powershell
cd .tools\citeflow; .venv\Scripts\python.exe -m evaluation.score ..\..\data\eval\dev-local-<time>.jsonl; cd ..\..
```

The sealed-set results are in `evaluation/results/` with the SHA-256 of each run file; `evaluation/report.md` is made from them with `.venv\Scripts\python.exe -m evaluation.report`.

After an API change, regenerate the web types:

```powershell
.venv\Scripts\python.exe -m tools.export_openapi
npm --prefix web run gen:api
```

## Documentation

`evaluation/report.md` (routing evaluation) and `loadtest/report.md` (load tests) hold the results. Planning documents are in `docs/`. Start with `docs/PRD.md`, then `docs/TRD.md`. Decisions the plans do not cover are in `docs/DECISIONS.md`; risks, assumptions, issues and dependencies are in `docs/RAID.md`.

## License

MIT. See `LICENSE`.
