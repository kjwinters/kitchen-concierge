resource "google_cloud_run_v2_service" "kitchen_concierge" {
  project  = var.project_id
  name     = var.service_name
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.concierge_runtime.email

    scaling {
      min_instance_count = 0
      max_instance_count = 5
    }

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }
      }

      env {
        name  = "ENVIRONMENT"
        value = var.environment
      }

      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }

      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }

      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "true"
      }

      env {
        name  = "SECRET_BACKEND"
        value = "gcp_secret_manager"
      }

      env {
        name  = "STORAGE_BACKEND"
        value = "firestore"
      }

      env {
        name  = "OTEL_EXPORTER"
        value = "gcp_trace"
      }

      env {
        name  = "PII_REDACTION_BACKEND"
        value = "cloud_dlp"
      }

      env {
        name  = "MODEL_FAST"
        value = var.model_fast
      }

      env {
        name  = "MODEL_REASONING"
        value = var.model_reasoning
      }

      env {
        name  = "MODEL_FRONTIER"
        value = var.model_frontier
      }

      env {
        name  = "MAX_GROCERY_ORDER_USD"
        value = tostring(var.max_grocery_order_usd)
      }

      env {
        name = "GROCERY_API_KEY"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.runtime_secrets["${var.service_name}-grocery-api-key"].secret_id
            version = "latest"
          }
        }
      }

      env {
        name = "SESSION_DB_URL"
        value_source {
          secret_key_ref {
            secret  = google_secret_manager_secret.runtime_secrets["${var.service_name}-session-db-url"].secret_id
            version = "latest"
          }
        }
      }
    }
  }

  depends_on = [
    google_project_service.enabled_apis,
    google_secret_manager_secret_iam_member.runtime_secret_access,
    google_firestore_database.pantry_state,
  ]
}
