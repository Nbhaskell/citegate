terraform {
  required_version = ">= 1.17"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12"
    }
  }
  # The bucket is made once by hand (docs/DEPLOY.md, "Bootstrap"); its name is given at init:
  # terraform init -backend-config="bucket=<project>-tfstate"
  backend "gcs" {
    prefix = "citegate"
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
  # The budget API needs a project to bill the API call to.
  billing_project       = var.project_id
  user_project_override = true
}
