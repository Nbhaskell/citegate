output "url" {
  value = google_cloud_run_v2_service.gateway.uri
}

# The four values below go into the repository's Actions variables (not secrets).
output "github_variables" {
  value = {
    GCP_PROJECT      = var.project_id
    GCP_REGION       = var.region
    GCP_WIF_PROVIDER = google_iam_workload_identity_pool_provider.github.name
    GCP_DEPLOY_SA    = google_service_account.deploy.email
  }
}
