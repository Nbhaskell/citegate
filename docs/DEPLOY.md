# Deploying CiteGate to Google Cloud

The cloud stack exists only for fixed periods. Each period is: **bootstrap** (once), **apply**, **deploy**, **check**, **destroy**, then a check of the billing report. Every command is for Windows PowerShell and runs from the repository root unless a step says otherwise.

What runs where:

| Part | Where | Made by |
|---|---|---|
| Gateway and dashboard (one image) | Cloud Run, `us-east5`, 0 to 2 instances, 20 requests each | Terraform + the `deploy` workflow |
| Images | Artifact Registry (newest 2 kept) | Terraform |
| Secrets | Secret Manager (values added by hand, never in Terraform state) | Terraform + `gcloud` |
| Deploy rights | Workload Identity Federation for this repository's `main` branch | Terraform |
| Budget alert | Billing account, 50 / 90 / 100 % of `budget_usd` | Terraform |
| Postgres | Neon free plan (scales to zero) | By hand (D-031) |
| Local model | Ollama on the home PC, through a Cloudflare Tunnel behind an Access service token | By hand |
| Terraform state | A Cloud Storage bucket in `us-central1` | By hand, once |

Prices and free tiers were checked on 2026-12-15 (D-031). With min instances 0, nothing in Cloud Run is billed while idle.

## Tools

```powershell
winget install --id Hashicorp.Terraform -e
```

```powershell
winget install --id Google.CloudSDK -e
```

```powershell
winget install --id Cloudflare.cloudflared -e
```

Open a new terminal after the installs, so the new `PATH` is read.

## 1. Bootstrap (once)

1. In the Google Cloud console, make a project (for example `citegate-demo-123456`) and link it to a billing account.
2. Sign in and pick the project:

```powershell
gcloud auth login
```

```powershell
gcloud auth application-default login
```

```powershell
gcloud config set project citegate-demo-123456
```

3. Make the state bucket (Standard storage in `us-central1` is inside the free tier; versioning keeps old state):

```powershell
gcloud storage buckets create gs://citegate-demo-123456-tfstate --location=us-central1 --uniform-bucket-level-access --public-access-prevention
```

```powershell
gcloud storage buckets update gs://citegate-demo-123456-tfstate --versioning
```

4. Turn on the Cloud Resource Manager API (free). Terraform reads the project number before it can turn on any API itself:

```powershell
gcloud services enable cloudresourcemanager.googleapis.com
```

5. Make the Postgres database: in the Neon console, create a project in AWS US East 2 (Ohio), next to Cloud Run's `us-east5`, and copy the **direct** (not pooled) connection string. The direct string avoids PgBouncer, so asyncpg's statement cache works (D-021). Remove `&channel_binding=require` from it: asyncpg passes unknown URL parameters to the server, which refuses them. Keep `sslmode=require`.

6. Copy `infra/terraform.tfvars.example` to `infra/terraform.tfvars` (git-ignored) and fill in the project, the billing account id (`gcloud billing accounts list`) and the repository.

## 2. Apply

Secrets need a value before Cloud Run can start, so the first apply is in two steps.

```powershell
cd infra
```

```powershell
terraform init -backend-config="bucket=citegate-demo-123456-tfstate"
```

```powershell
terraform apply -target="google_secret_manager_secret.env"
```

Add one value to each secret. The helper writes the value to a file without a trailing new line, sends it and deletes the file:

```powershell
function Add-Secret($name, $value) { $f = New-TemporaryFile; [IO.File]::WriteAllText($f, $value); gcloud secrets versions add "citegate-$name" --data-file="$f"; Remove-Item $f }
```

```powershell
Add-Secret database-url "postgresql://...neon.tech/neondb?sslmode=require"
```

```powershell
Add-Secret session-secret (..\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))")
```

Cloud Run reads each secret when a revision starts. After a new `Add-Secret` on a running service, start a new revision (run the deploy job again, or `gcloud run services update citegate --region us-central1`).

For the admin login, run `..\.venv\Scripts\python.exe -m citegate.db hash-password`, type the password twice, and pass the printed hash (without the quotes) to `Add-Secret admin-password-hash '<hash>'`. Single quotes keep PowerShell from reading the `$` signs.

Then the rest:

```powershell
terraform apply
```

If the apply fails with `Error 409` on the workload identity pool, the pool of an earlier period (within 30 days) is still kept by Google. Restore it and its provider, bring both into the state, and apply again:

```powershell
gcloud iam workload-identity-pools undelete github --location=global
gcloud iam workload-identity-pools providers undelete github --workload-identity-pool=github --location=global
terraform import google_iam_workload_identity_pool.github projects/<project>/locations/global/workloadIdentityPools/github
terraform import google_iam_workload_identity_pool_provider.github projects/<project>/locations/global/workloadIdentityPools/github/providers/github
```

A new permission can take a few minutes to reach every Google service: if the first deploy job fails with `iam.serviceAccounts.getAccessToken denied`, run it again after two minutes.

The outputs give the service URL and four values. Put the four values in the repository as Actions **variables** (Settings, Secrets and variables, Actions, Variables). They are not secrets: the deploy job gets a short-lived token through OIDC.

```powershell
terraform output github_variables
```

Before the first request, make an API key in the cloud database (the API makes the tables at start, but the first apply runs a sample image, so run the migration from here):

```powershell
$env:CITEGATE_DATABASE_URL = "postgresql://...neon.tech/neondb?sslmode=require"
```

```powershell
..\.venv\Scripts\python.exe -m citegate.db migrate
```

```powershell
..\.venv\Scripts\python.exe -m citegate.db add-key cloud-check --rate 60 --daily-usd 0.05
```

```powershell
Remove-Item Env:CITEGATE_DATABASE_URL
```

The key is shown once. Keep it only in your password manager or in this terminal.

## 3. Deploy

In GitHub, Actions, **deploy**, Run workflow on `main`. The job builds the image, pushes it, deploys a new revision and calls `/api/status`. Terraform ignores later image changes, so `terraform apply` never puts the sample image back.

## 4. Tunnel to the home PC (optional)

Needs a domain whose DNS is on Cloudflare: Access protects a hostname in that domain.

1. Make the tunnel and its hostname:

```powershell
cloudflared tunnel login
```

```powershell
cloudflared tunnel create citegate-ollama
```

```powershell
cloudflared tunnel route dns citegate-ollama ollama.example.com
```

2. Copy `deploy/cloudflared.example.yml` to `%USERPROFILE%\.cloudflared\config.yml` and fill in the tunnel id and hostname. Ollama stays on `127.0.0.1`; the tunnel sends `Host: localhost`, which Ollama needs.
3. In the Cloudflare Zero Trust dashboard (Free plan), **before the tunnel runs for the first time**:
   - Zero Trust, Access controls, Service credentials: make a service token `citegate-gateway`. The secret is shown once.
   - Zero Trust, Access controls, Applications, Add an application, Self-hosted and private: public hostname `ollama.example.com`, one policy `gateway only` with action **Service Auth** and the include rule **Service Token** = `citegate-gateway`. No other policy. Check that the application shows in the Applications list after the save: until then, the hostname is open to anyone while the tunnel runs.
4. Add the token to Secret Manager and tell Terraform about it, in `terraform.tfvars`:

```hcl
ollama_url       = "https://ollama.example.com"
optional_secrets = ["ollama-access-id", "ollama-access-secret"]
```

```powershell
terraform apply -target="google_secret_manager_secret.env"
```

```powershell
Add-Secret ollama-access-id "<client id>.access"
```

```powershell
Add-Secret ollama-access-secret "<client secret>"
```

```powershell
terraform apply
```

5. Run the tunnel only while it is needed:

```powershell
cloudflared tunnel run citegate-ollama
```

6. Check it before anything uses it. Without the token the answer must be 403; with the token (`CF-Access-Client-Id` and `CF-Access-Client-Secret` headers) it is Ollama's JSON:

```powershell
Invoke-WebRequest -UseBasicParsing https://ollama.example.com/api/version
```

Hosted fallback (Claude Haiku) needs `allow_hosted = true`, `"anthropic-api-key"` in `optional_secrets` and `Add-Secret anthropic-api-key ...`. Turn it off again after the check. The global daily limit (`$1.00`) and each key's limit still apply.

## 5. Check

In the dashboard (the service URL), Routes, New rule: name `cloud-check`, step 1 `ollama` / `citetune-q4-half-flag4:4b` / 20 s, step 2 `anthropic` / `claude-haiku-5-5` / 60 s, cache time 0 (so every request really goes to a model), not the default. Then, with the key from step 2 in `$env:CITEGATE_API_KEY`:

```powershell
$url = (terraform output -raw url)
```

```powershell
Invoke-RestMethod "$url/api/status"
```

```powershell
$h = @{ Authorization = "Bearer $env:CITEGATE_API_KEY"; "X-CiteGate-Tag" = "cloud-check" }
```

```powershell
Invoke-RestMethod "$url/v1/chat/completions" -Method Post -Headers $h -ContentType "application/json" -Body '{"model":"cloud-check","messages":[{"role":"user","content":"Synthetic test: say ok."}]}'
```

Use `Invoke-WebRequest` in place of `Invoke-RestMethod` to see the `X-CiteGate-Model` response header, which names the model that answered: `citetune-q4-half-flag4:4b` with the tunnel on; `claude-haiku-5-5` after `cloudflared` is stopped (the Requests screen shows the failed first step). Without hosted calls on, the fallback answers `hosted_off` instead.

## 6. Destroy

```powershell
terraform destroy
```

This removes the Cloud Run service, the images, the secrets, the service accounts, the identity pool and the budget. The APIs stay enabled (free). Deleted identity pools are kept for 30 days by Google; a new apply within 30 days restores them (section 2). The secret values are deleted with the secrets, so a new period adds them again.

Not removed by Terraform: the state bucket (a few kilobytes, inside the free tier; delete it after the last period with `gcloud storage rm -r gs://citegate-demo-123456-tfstate`), the Neon project (free; delete it in the Neon console when it is no longer needed), and the Cloudflare tunnel, hostname and Access application (free; `cloudflared tunnel delete citegate-ollama`).

## 7. Billing check

After the destroy:

1. `gcloud run services list` and `gcloud artifacts repositories list` show nothing for the project.
2. In the console, Billing, Reports: filter on the project for the period. Record the total in `docs/DECISIONS.md`.
3. The next day, check the report again: usage reaches the report with a delay.
