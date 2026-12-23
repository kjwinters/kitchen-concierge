locals {
  runtime_sa_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/datastore.user",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_service_account" "concierge_runtime" {
  account_id   = "${var.service_name}-runtime"
  display_name = "Kitchen Concierge Runtime Service Account"
  description  = "Least-privilege runtime identity for Kitchen Concierge ADK agents."
  project      = var.project_id

  depends_on = [google_project_service.enabled_apis]
}

resource "google_project_iam_member" "concierge_runtime_roles" {
  for_each = local.runtime_sa_roles

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.concierge_runtime.email}"
}
