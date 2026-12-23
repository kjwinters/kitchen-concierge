# Deployment & Infrastructure Guide

Kitchen Concierge supports three production deployment paths on Google Cloud—all backed by
least-privilege IAM, Google Cloud Secret Manager, Cloud DLP PII redaction, Firestore persistence,
and OpenTelemetry Cloud Trace export.

## 1. Provision Core Infrastructure with Terraform

```bash
cd deployment/terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your GCP project_id

terraform init
terraform plan
terraform apply
```

Populate Secret Manager versions out-of-band (never commit secret values to Git or Terraform):

```bash
printf '%s' "$GROCERY_API_KEY" | gcloud secrets versions add kitchen-concierge-grocery-api-key --data-file=-
printf '%s' "$SESSION_DB_URL"  | gcloud secrets versions add kitchen-concierge-session-db-url --data-file=-
```

## 2. Deploy via Google ADK CLI (`adk deploy`)

### Option A: Cloud Run (with ADK Web UI)

```bash
export GOOGLE_CLOUD_PROJECT="your-gcp-project-id"
export GOOGLE_CLOUD_LOCATION="us-central1"

adk deploy cloud_run \
  --project="$GOOGLE_CLOUD_PROJECT" \
  --region="$GOOGLE_CLOUD_LOCATION" \
  --service_name=kitchen-concierge \
  --app_name=kitchen_concierge \
  --with_ui \
  kitchen_concierge
```

### Option B: Vertex AI Agent Engine (Managed Sessions + Memory Bank + Cloud Trace)

```bash
adk deploy agent_engine \
  --project="$GOOGLE_CLOUD_PROJECT" \
  --region="$GOOGLE_CLOUD_LOCATION" \
  --display_name="Kitchen Concierge" \
  --otel_to_cloud \
  kitchen_concierge
```

Once deployed, set `MEMORY_BACKEND=vertex_memory_bank` and `VERTEX_AGENT_ENGINE_ID=<id>` to
route long-term culinary memory directly to Vertex AI Memory Bank.

## 3. Deploy via `agents-cli` / Agent Starter Pack Workflow

You can also drive evaluation, linting, and Cloud Run / Agent Engine deployments using Google's
unified `agents-cli` (successor to `agent-starter-pack`) or the included `cloudbuild.yaml` and
GitHub Actions CI workflow (`.github/workflows/ci.yml`):

```bash
# Run offline deterministic golden evals locally or in CI
make eval

# Run live ADK AgentEvaluator against Gemini / Vertex AI
make eval-live

# Submit Cloud Build pipeline (test -> eval -> docker build -> Cloud Run deploy)
gcloud builds submit --config=cloudbuild.yaml .
```
