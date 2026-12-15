data "google_project" "this" {}

resource "google_billing_budget" "citegate" {
  billing_account = var.billing_account
  display_name    = "CiteGate"
  budget_filter {
    projects = ["projects/${data.google_project.this.number}"]
  }
  amount {
    specified_amount {
      currency_code = "USD"
      units         = tostring(var.budget_usd)
    }
  }
  # E-mails go to the billing account's admins.
  threshold_rules {
    threshold_percent = 0.5
  }
  threshold_rules {
    threshold_percent = 0.9
  }
  threshold_rules {
    threshold_percent = 1.0
  }
  depends_on = [google_project_service.api]
}
