locals {
  apis = [
    "artifactregistry.googleapis.com",
    "billingbudgets.googleapis.com",
    "cloudresourcemanager.googleapis.com", # also turned on in the bootstrap: the plan reads the project
    "iam.googleapis.com",
    "iamcredentials.googleapis.com",
    "run.googleapis.com",
    "secretmanager.googleapis.com",
    "sts.googleapis.com",
  ]
  # secret name -> environment variable in the container
  secret_env = merge(
    {
      "database-url"        = "CITEGATE_DATABASE_URL"
      "session-secret"      = "CITEGATE_SESSION_SECRET"
      "admin-password-hash" = "CITEGATE_ADMIN_PASSWORD_HASH"
    },
    { for s in var.optional_secrets : s => {
      "anthropic-api-key"    = "ANTHROPIC_API_KEY"
      "ollama-access-id"     = "CITEGATE_OLLAMA_ACCESS_ID"
      "ollama-access-secret" = "CITEGATE_OLLAMA_ACCESS_SECRET"
      "otlp-headers"         = "CITEGATE_OTLP_HEADERS"
    }[s] }
  )
  plain_env = { for k, v in {
    CITEGATE_DEPLOYED      = "true"
    CITEGATE_ALLOW_HOSTED  = tostring(var.allow_hosted)
    CITEGATE_OLLAMA_URL    = var.ollama_url
    CITEGATE_OTLP_ENDPOINT = var.otlp_endpoint
  } : k => v if v != "" }
}

resource "google_project_service" "api" {
  for_each = toset(local.apis)
  service  = each.value
  # Leave the APIs on at destroy: turning them off is slow and costs nothing to keep.
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  repository_id = "citegate"
  format        = "DOCKER"
  location      = var.region
  # Keep only the newest images, so storage stays inside the free 0.5 GB.
  cleanup_policies {
    id     = "keep-newest"
    action = "KEEP"
    most_recent_versions {
      keep_count = 2
    }
  }
  cleanup_policies {
    id     = "delete-rest"
    action = "DELETE"
    condition {
      tag_state = "ANY"
    }
  }
  depends_on = [google_project_service.api]
}

# Values are added by hand (docs/DEPLOY.md), so no secret is ever in the Terraform state.
resource "google_secret_manager_secret" "env" {
  for_each  = local.secret_env
  secret_id = "citegate-${each.key}"
  replication {
    auto {}
  }
  depends_on = [google_project_service.api]
}

resource "google_service_account" "run" {
  account_id   = "citegate-run"
  display_name = "CiteGate service (runtime)"
}

resource "google_secret_manager_secret_iam_member" "run_reads" {
  for_each  = google_secret_manager_secret.env
  secret_id = each.value.id
  role      = "roles/secretmanager.secretAccessor"
  member    = google_service_account.run.member
}

resource "google_cloud_run_v2_service" "gateway" {
  name                = "citegate"
  location            = var.region
  ingress             = "INGRESS_TRAFFIC_ALL"
  deletion_protection = false

  template {
    service_account                  = google_service_account.run.email
    max_instance_request_concurrency = 20 # two per pool connection; chosen from the Phase 7 load test (D-035)
    scaling {
      min_instance_count = 0 # nothing is billed while idle
      max_instance_count = 2
    }
    containers {
      image = var.image
      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
        cpu_idle = true # CPU only during requests (request-based billing)
      }
      dynamic "env" {
        for_each = local.plain_env
        content {
          name  = env.key
          value = env.value
        }
      }
      dynamic "env" {
        for_each = local.secret_env
        content {
          name = env.value
          value_source {
            secret_key_ref {
              secret  = google_secret_manager_secret.env[env.key].secret_id
              version = "latest" # read when a revision starts: a new version needs a new revision
            }
          }
        }
      }
    }
  }

  lifecycle {
    # The deploy job sets the image; apply must not put the first one back.
    ignore_changes = [template[0].containers[0].image, client, client_version]
    precondition {
      condition     = !var.allow_hosted || contains(var.optional_secrets, "anthropic-api-key")
      error_message = "allow_hosted needs \"anthropic-api-key\" in optional_secrets."
    }
  }
  depends_on = [google_secret_manager_secret_iam_member.run_reads]
}

# Public URL: every /v1 call needs an API key, and the dashboard its own login.
resource "google_cloud_run_v2_service_iam_member" "public" {
  name     = google_cloud_run_v2_service.gateway.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "allUsers"
}
