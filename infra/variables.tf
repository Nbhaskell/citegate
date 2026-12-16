variable "project_id" {
  type        = string
  description = "Google Cloud project for CiteGate."
}

variable "region" {
  type        = string
  default     = "us-east5" # Columbus, next to Neon AWS us-east-2; Cloud Run tier 1 (D-035)
  description = "Region for Cloud Run and Artifact Registry."
}

variable "billing_account" {
  type        = string
  description = "Billing account id (XXXXXX-XXXXXX-XXXXXX) for the budget alert."
}

variable "budget_usd" {
  type        = number
  default     = 5
  description = "Monthly budget for the project; alerts at 50, 90 and 100 percent."
}

variable "github_repo" {
  type        = string
  description = "owner/name of the GitHub repository allowed to deploy."
}

variable "image" {
  type        = string
  default     = "us-docker.pkg.dev/cloudrun/container/hello" # until the first deploy job
  description = "First image only; the deploy job sets later ones, and Terraform leaves them."
}

variable "ollama_url" {
  type        = string
  default     = ""
  description = "https URL of the Cloudflare Tunnel to the home PC's Ollama; empty: no local model."
}

variable "allow_hosted" {
  type        = bool
  default     = false
  description = "Hosted model calls (Claude). Off unless a check needs them."
}

variable "otlp_endpoint" {
  type        = string
  default     = ""
  description = "OTLP/HTTP endpoint for traces and metrics (Grafana Cloud); empty: tracing off."
}

variable "optional_secrets" {
  type        = list(string)
  default     = []
  description = "Extra secrets to make and pass to the service; each needs a version before apply."
  validation {
    condition = alltrue([for s in var.optional_secrets : contains(
      ["anthropic-api-key", "ollama-access-id", "ollama-access-secret", "otlp-headers"], s
    )])
    error_message = "Use only anthropic-api-key, ollama-access-id, ollama-access-secret, otlp-headers."
  }
}
