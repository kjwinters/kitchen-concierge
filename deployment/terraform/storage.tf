resource "google_artifact_registry_repository" "concierge_images" {
  project       = var.project_id
  location      = var.region
  repository_id = var.service_name
  description   = "Docker container images for Kitchen Concierge ADK service."
  format        = "DOCKER"

  depends_on = [google_project_service.enabled_apis]
}

resource "google_firestore_database" "pantry_state" {
  project     = var.project_id
  name        = "(default)"
  location_id = var.firestore_location
  type        = "FIRESTORE_NATIVE"

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket" "adk_artifacts" {
  project                     = var.project_id
  name                        = "${var.project_id}-${var.service_name}-artifacts"
  location                    = var.region
  uniform_bucket_level_access = true
  force_destroy               = false

  versioning {
    enabled = true
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_storage_bucket_iam_member" "adk_artifacts_rw" {
  bucket = google_storage_bucket.adk_artifacts.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.concierge_runtime.email}"
}
