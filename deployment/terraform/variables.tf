variable "project_id" {
  description = "Google Cloud project ID where Kitchen Concierge resources are provisioned."
  type        = string
}

variable "region" {
  description = "Primary Google Cloud region for Cloud Run, Artifact Registry, and Vertex AI."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (development, staging, production)."
  type        = string
  default     = "production"
}

variable "service_name" {
  description = "Name of the Cloud Run service and base prefix for provisioned resources."
  type        = string
  default     = "kitchen-concierge"
}

variable "container_image" {
  description = "Container image URI deployed to Cloud Run (built via Cloud Build or ADK CLI)."
  type        = string
  default     = "us-central1-docker.pkg.dev/example-project/kitchen-concierge/kitchen-concierge:latest"
}

variable "model_fast" {
  description = "Gemini 4 model for fast routing, pantry analysis, critic, and compaction tasks."
  type        = string
  default     = "gemini-4-hydrogen"
}

variable "model_reasoning" {
  description = "Gemini 4 model for multi-constraint recipe planning and substitution reasoning."
  type        = string
  default     = "gemini-4-neon"
}

variable "model_frontier" {
  description = "Gemini 4 frontier model for high-complexity dynamic escalations."
  type        = string
  default     = "gemini-4-carbon"
}

variable "max_grocery_order_usd" {
  description = "Hard spending cap enforced by the Kitchen Concierge policy guardrail plugin."
  type        = number
  default     = 150
}

variable "firestore_location" {
  description = "Firestore database location ID (e.g., nam5 or us-central1)."
  type        = string
  default     = "us-central1"
}
