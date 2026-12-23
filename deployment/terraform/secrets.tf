# Secret Manager shells only — secret payloads are NEVER stored in Terraform state or Git.
# Populate secret versions out-of-band via `gcloud secrets versions add ...`.

locals {
  managed_secrets = toset([
    "${var.service_name}-gemini-api-key",
    "${var.service_name}-grocery-api-key",
    "${var.service_name}-session-db-url",
  ])
}

resource "google_secret_manager_secret" "runtime_secrets" {
  for_each = local.managed_secrets

  project   = var.project_id
  secret_id = each.value

  labels = {
    app         = var.service_name
    environment = var.environment
  }

  replication {
    auto {}
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_secret_manager_secret_iam_member" "runtime_secret_access" {
  for_each = local.managed_secrets

  project   = var.project_id
  secret_id = google_secret_manager_secret.runtime_secrets[each.value].secret_id
  role      = "roles/secretmanager.secretAccessor"
  member    = "serviceAccount:${google_service_account.concierge_runtime.email}"
}
