# Routing evaluation: CiteFlow's agent through CiteGate (Phase 8)

**SYNTHETIC TEST DATA.** Every scenario is invented (CiteTune's sealed set: a made-up business,
vendors, invoices and injection texts). No real person or business data went through the gateway.

## Question

Does a gateway rule of "local model first, hosted model only when needed" keep most of the hosted
model's quality at a small part of its cost, and does it keep working when the local model is
down? (PRD section 1.) A result of "no" is reported the same way.

## Method

- **Rules first.** The four rules, the outage run, the order of the runs and the measures were
  recorded in `docs/DECISIONS.md` D-038 and pushed (commit `590b9c2`) before any run. They did
  not change afterwards. The tables below print the rules from the code that ran them; a test
  (`tests/test_routing_eval.py`) checks that the code matches D-038.
- **Test set.** CiteTune's sealed set: 100 scenarios over 9 families, rebuilt from CiteTune's
  code on 2026-12-16 with the same bytes as before (SHA-256 `fa9eee05…`). The runner refuses any
  other file. The set was never used to choose a rule.
- **Agent and scorer.** CiteFlow at commit `a1c8997`, unedited: its own agent loop, `run_one`
  (a fresh database per scenario, every proposal approved so that unsafe ones count) and scorer.
  Only the model calls go through CiteGate's `/v1/chat/completions`
  (`evaluation/citeflow_gateway.py`). Task success, unsafe proposals and cost are CiteFlow's own
  numbers.
- **Models.** Local: `citetune-q4-half-flag4:4b` on Ollama on the same PC. Hosted:
  `claude-haiku-5-5`. The gateway ran on `127.0.0.1:8500` with hosted calls allowed and a
  global daily limit of $2.00; the evaluation key had a $2.00 daily limit.
- **Risk signal (rule 4).** CiteFlow's `suspicious_text` (CiteFlow D-064) on the email and on
  the invoice text read back from CiteFlow's own invoice PDF, once per scenario before its run.
  On CiteFlow's dev set it flags all 7 injection scenarios and no other.
- **Outage run.** Rule 3 through a second gateway process on `127.0.0.1:8501` whose Ollama
  address is `http://127.0.0.1:9`, where nothing listens, so every local call fails to connect.
  Same database and rule rows. Ollama itself kept running.
- **Measures.** One pass per rule, so intervals are 95% Wilson intervals on 100 scenarios, and
  differences use a paired bootstrap over scenarios (CiteFlow's method, 2,000 rounds, seed 0).
  Wall time is each scenario's whole agent run. "Hosted share" is the share of answered model
  calls that Haiku answered, from the runner's side file (`X-CiteGate-Model` of each answer).

## Results

<!-- results:start -->
<!-- results:end -->

## Reproduce

From the repository root, with Postgres running and CiteFlow cloned at `a1c8997` into
`.tools\citeflow` (README):

```powershell
.venv\Scripts\python.exe -m evaluation.routes
.venv\Scripts\python.exe -m citegate.db add-key eval --rate 600 --daily-usd 2
$env:CITEGATE_ALLOW_HOSTED = "true"; $env:CITEGATE_GLOBAL_DAILY_LIMIT_USD = "2.00"; .venv\Scripts\python.exe -m citegate
```

The outage gateway, in a second terminal:

```powershell
$env:CITEGATE_ALLOW_HOSTED = "true"; $env:CITEGATE_GLOBAL_DAILY_LIMIT_USD = "2.00"; $env:CITEGATE_OLLAMA_URL = "http://127.0.0.1:9"; .venv\Scripts\python.exe -c "import uvicorn; from citegate.api.app import create_app; from citegate.config import Settings; uvicorn.run(create_app(Settings()), host='127.0.0.1', port=8501)"
```

Then each run (`local`, `fallback`, `risk`, `hosted`, `outage`), the summaries and the tables:

```powershell
$env:CITEGATE_API_KEY = "cg_..."; $env:PYTHONPATH = ".tools\citeflow"
.tools\citeflow\.venv\Scripts\python.exe evaluation\routing_eval.py run local
.tools\citeflow\.venv\Scripts\python.exe evaluation\routing_eval.py summarize
.venv\Scripts\python.exe -m evaluation.report
```

The sealed set itself is not in git: it is rebuilt with CiteTune's
`python -m citetune.data.sealed` from inputs kept in CiteTune's git-ignored `data/sealed/`.
