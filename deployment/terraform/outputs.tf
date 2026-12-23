output "cloud_run_service_url" {
  description = "HTTPS endpoint for the deployed Kitchen Concierge Cloud Run service."
  value       = google_cloud_run_v2_service.kitchen_concierge.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege service account email used by Kitchen Concierge."
  value       = google_service_account.concierge_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry repository path for container images."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.concierge_images.repository_id}"
}

output "artifacts_bucket_name" {
  description = "GCS bucket provisioned for ADK artifacts and Agent Engine staging."
  value       = google_storage_bucket.adk_artifacts.name
}

output "managed_secret_ids" {
  description = "Secret Manager secret resource IDs provisioned for secure credential injection."
  value       = [for s in google_secret_manager_secret.runtime_secrets : s.secret_id]
}
