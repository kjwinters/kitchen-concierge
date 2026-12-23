.PHONY: install lint test eval eval-live web cli tf-validate deploy-cloud-run deploy-agent-engine

PYTHON ?= .venv/bin/python
ADK ?= .venv/bin/adk

install:
	uv venv .venv --python 3.12
	uv pip install --python $(PYTHON) -e ".[dev]"

lint:
	.venv/bin/ruff check kitchen_concierge tests eval

test:
	ENVIRONMENT=test .venv/bin/pytest

eval:
	ENVIRONMENT=test $(PYTHON) -m eval.run_evals --mode offline

eval-live:
	$(ADK) eval kitchen_concierge eval/kitchen_concierge.evalset.json \
		--config_file_path eval/eval_config.json \
		--print_detailed_results

web:
	$(ADK) web .

cli:
	$(PYTHON) -m kitchen_concierge.cli

tf-validate:
	cd deployment/terraform && terraform fmt -check -recursive && terraform init -backend=false && terraform validate

# Deploy directly via Google ADK CLI (requires authenticated gcloud + GOOGLE_CLOUD_PROJECT)
deploy-cloud-run:
	$(ADK) deploy cloud_run \
		--project=$${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT} \
		--region=$${GOOGLE_CLOUD_LOCATION:-us-central1} \
		--service_name=kitchen-concierge \
		--app_name=kitchen_concierge \
		--with_ui \
		kitchen_concierge

deploy-agent-engine:
	$(ADK) deploy agent_engine \
		--project=$${GOOGLE_CLOUD_PROJECT:?Set GOOGLE_CLOUD_PROJECT} \
		--region=$${GOOGLE_CLOUD_LOCATION:-us-central1} \
		--display_name="Kitchen Concierge" \
		--otel_to_cloud \
		kitchen_concierge
