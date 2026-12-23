terraform {
  required_version = ">= 1.6.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 6.0"
    }
  }

  # Uncomment and configure a GCS bucket for team remote state management:
  # backend "gcs" {
  #   bucket = "your-terraform-state-bucket"
  #   prefix = "kitchen-concierge/state"
  # }
}

provider "google" {
  project = var.project_id
  region  = var.region
}
