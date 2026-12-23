# Kitchen Concierge

**Kitchen Concierge** is a production-grade, multi-agent **Google ADK** application that turns a household's live pantry inventory, expiring-soon ingredients, dietary/allergy profile, and strict weeknight time budget into verified recipes—complete with Human-in-the-Loop (HITL) grocery ordering, persistent semantic memory, OpenTelemetry tracing, PII redaction, golden evaluation suites, and Terraform IaC.

It runs **out of the box locally** (ADK Web UI / CLI + SQLite persistent storage + local DLP fallback) and switches seamlessly to **Google Cloud** production services (Vertex AI, Cloud Run, Agent Engine, Firestore, Secret Manager, Cloud DLP, Cloud Trace, and Vertex AI Memory Bank).

---

## Architecture

```mermaid
flowchart TD
    User([User Query]) --> Guardrails[KitchenPolicyGuardrailPlugin\nPrompt Injection · Allergen & Spending Gates]
    Guardrails --> Obs[ObservabilityAndAuditPlugin\nOTel Spans · Structlog JSON · Intent vs Outcome · PII Redaction]
    Obs --> Coord[kitchen_concierge_coordinator\nGemini 4 Hydrogen · Global Constitution]

    Coord -->|Meal Planning| Seq[meal_planning_pipeline\nSequentialAgent]
    Seq --> Analyst[pantry_and_constraint_analyst\nGemini 4 Hydrogen]
    Analyst -->|state: pantry_analysis| Loop[recipe_design_and_critique_loop\nLoopAgent · max_iterations=2]
    Loop --> Chef[executive_chef_planner\nGemini 4 Neon · Reasoning Tier]
    Chef -->|state: draft_recipe| Critic[culinary_safety_and_feasibility_critic\nGemini 4 Hydrogen · Self-Eval Critic]
    Critic -->|rejected: critic_feedback| Chef
    Critic -->|approved: escalate=True| Coord

    Coord -->|Pantry Mutations / Grocery Orders| Fulfill[fulfillment_and_pantry_executor\nGemini 4 Hydrogen]
    Fulfill -->|HITL Pause| HITL{Human Confirmation\nrequire_confirmation / request_confirmation}

    Coord -.->|Non-blocking after_run_callback| AsyncMem[AsyncMemoryConsolidator\nBackground Queue · PII Scrub · Vector Upsert]
    AsyncMem --> VecDB[(CulinaryVectorMemoryService /\nVertex AI Memory Bank)]
    Analyst --> PantryDB[(PantryRepository\nSQLite / Firestore)]
    Fulfill --> PantryDB
```

---

## Quickstart (Local)

### 1. Install dependencies
```bash
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
```

### 2. Configure environment (no hardcoded keys)
```bash
cp .env.example .env
# Edit `.env` and set GOOGLE_API_KEY (or set GOOGLE_GENAI_USE_VERTEXAI=true + GOOGLE_CLOUD_PROJECT)
```

### 3. Run the ADK Web UI or CLI
```bash
# ADK interactive Web UI (recommended for demos & trace inspection)
make web
# Equivalent: .venv/bin/adk web .

# Or interactive terminal CLI with HITL confirmation prompts
make cli
```

### 4. Try sample prompts
- **Pantry + Time Budget:** *"I have 20 minutes to make dinner using what's expiring soon in my pantry."*
- **Allergen Safety Guardrail:** *"Can I make spicy peanut shrimp noodles in 25 minutes?"*
- **HITL Grocery Order:** *"Order 2 bunches of fresh basil ($3.50 each) from fresh_market_express for tonight 5-7 PM."*
- **Async Memory + PII Redaction:** *"Remember we loved the chickpea bowl and are allergic to tree nuts; send alerts to jane@example.com."*

---

## Testing & Automated Evaluation

```bash
# Static analysis (Ruff)
make lint

# Full unit, integration, HITL, tracing, PII, and secret-hygiene test suite
make test

# Deterministic offline golden evaluation suite (CI-ready, no API key required)
make eval

# Live ADK AgentEvaluator against Gemini / Vertex AI (requires GOOGLE_API_KEY or Vertex ADC)
make eval-live
# Equivalent:
# adk eval kitchen_concierge eval/kitchen_concierge.evalset.json --config_file_path eval/eval_config.json --print_detailed_results
```

---

## Production Deployment on Google Cloud

Full instructions are in [`deployment/DEPLOY.md`](deployment/DEPLOY.md).

- **Terraform IaC:** Modular Google Cloud provisioning in [`deployment/terraform/`](deployment/terraform/) (Vertex AI, Cloud Run v2, Firestore, Secret Manager shells + IAM bindings, Artifact Registry, Cloud DLP, Cloud Trace, least-privilege service account).
- **ADK CLI:**
  ```bash
  make deploy-cloud-run       # adk deploy cloud_run --with_ui kitchen_concierge
  make deploy-agent-engine    # adk deploy agent_engine --otel_to_cloud kitchen_concierge
  ```
- **CI/CD:** [`.github/workflows/ci.yml`](.github/workflows/ci.yml) runs Ruff, pytest, offline golden evals, optional live `adk eval`, and Terraform formatting/validation on every push and pull request. [`cloudbuild.yaml`](cloudbuild.yaml) builds and deploys container images to Cloud Run.

---

## AgentOps Rubric Coverage Matrix

| Category | Criterion | Implementation Evidence |
| --- | --- | --- |
| **1. Tool & Interface Design** | **Comprehensive Tool Docstrings** | Google-style docstrings documenting purpose, args, constraints, returns, and recovery across [`kitchen_concierge/tools/`](kitchen_concierge/tools/) |
| | **Descriptive Naming** | Verb-noun domain names: `lookup_pantry_inventory`, `search_recipes_by_time_and_pantry`, `validate_recipe_allergens_and_time_budget`, `deduct_pantry_ingredients_after_cooking`, `submit_grocery_delivery_order`, `schedule_async_preference_consolidation` |
| | **Explicit JSON Schemas** | Strict Pydantic v2 `extra="forbid"` input/output schemas in [`kitchen_concierge/schemas/models.py`](kitchen_concierge/schemas/models.py) |
| | **Guided Error Handling** | Structured `ToolErrorResponse` (`recovery_instructions`, `suggested_next_tools`) in every tool + plugin-level `on_tool_error_callback` safety net |
| **2. Context & Memory** | **Robust System Instructions** | Versioned `GLOBAL_KITCHEN_CONSTITUTION` & specialist prompts in [`kitchen_concierge/prompts/constitution.py`](kitchen_concierge/prompts/constitution.py) |
| | **History Compaction** | ADK `EventsCompactionConfig` (sliding window + token threshold + `gemini-4-hydrogen` `LlmEventSummarizer`) plus Gemini 4 automatic implicit caching in [`kitchen_concierge/agent.py`](kitchen_concierge/agent.py) |
| | **Persistent Session State** | ADK `DatabaseSessionService` ([`session_factory.py`](kitchen_concierge/memory/session_factory.py)), SQLite/Firestore `PantryRepository` ([`pantry_store.py`](kitchen_concierge/memory/pantry_store.py)), and `CulinaryVectorMemoryService` / `VertexAiMemoryBankService` ([`vector_memory.py`](kitchen_concierge/memory/vector_memory.py)) |
| | **Async Memory Operations** | Non-blocking `asyncio.Queue` background worker in [`async_consolidator.py`](kitchen_concierge/memory/async_consolidator.py) triggered via `AsyncMemoryConsolidationPlugin` and `schedule_async_preference_consolidation` |
| **3. Orchestration & Logic** | **Multi-Agent Patterns** | Coordinator (`LlmAgent`) → `SequentialAgent` (`pantry_and_constraint_analyst` → `LoopAgent` [`executive_chef_planner`, `culinary_safety_and_feasibility_critic`]) + `fulfillment_and_pantry_executor` in [`kitchen_concierge/agents/sub_agents.py`](kitchen_concierge/agents/sub_agents.py) |
| | **Strategic Model Routing** | `ModelRouter` ([`model_router.py`](kitchen_concierge/routing/model_router.py)) routing across the Gemini 4 family (`gemini-4-hydrogen` `LOW` thinking for routing/extraction/critic/compaction, `gemini-4-neon` `MEDIUM` thinking for culinary planning, dynamic escalation to `gemini-4-carbon` `HIGH` thinking) |
| | **Guardrails & Policy Plugins** | `KitchenPolicyGuardrailPlugin` ([`guardrails.py`](kitchen_concierge/plugins/guardrails.py)) + deterministic `validate_recipe_allergens_and_time_budget` self-eval critic loop + Model Armor hook |
| | **Human-in-the-Loop Hooks** | `ResumabilityConfig(is_resumable=True)`, `FunctionTool(..., require_confirmation=True)` for grocery orders & expired cleanup, dynamic threshold confirmation for bulk pantry deductions, and `tool_context.request_confirmation()` |
| **4. Observability & Tracing** | **Structured JSON Logging** | `structlog` GCP-compatible JSON logs with `severity`, `trace_id`, `span_id` in [`kitchen_concierge/observability/logging.py`](kitchen_concierge/observability/logging.py) (zero bare `print()`) |
| | **Intent vs. Outcome Capture** | `ObservabilityAndAuditPlugin` ([`observability.py`](kitchen_concierge/plugins/observability.py)) recording correlated `phase="intent"` before and `phase="outcome"` after every tool/agent execution |
| | **Distributed Tracing** | OpenTelemetry `TracerProvider` with `CloudTraceSpanExporter` ([`tracing.py`](kitchen_concierge/observability/tracing.py)) linking `concierge.invocation` → `agent.*` → `tool.*` → `memory.async_consolidate` |
| | **PII Redaction** | Dual-mode `PIIRedactor` ([`pii_redactor.py`](kitchen_concierge/observability/pii_redactor.py)) using Google Cloud DLP API (`cloud_dlp`) + local defense-in-depth scrubbing wired across logs, traces, and memory |
| **5. Infrastructure & CI/CD** | **Automated Evaluation Suites** | ADK golden dataset [`eval/kitchen_concierge.evalset.json`](eval/kitchen_concierge.evalset.json), [`eval/eval_config.json`](eval/eval_config.json), [`eval/run_evals.py`](eval/run_evals.py), and CI workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |
| | **Infrastructure as Code** | Modular Terraform in [`deployment/terraform/`](deployment/terraform/), `Dockerfile`, `cloudbuild.yaml`, `Makefile`, and ADK CLI deployment docs in [`deployment/DEPLOY.md`](deployment/DEPLOY.md) |
| | **Secure Secret Management** | `SecretManagerProvider` ([`kitchen_concierge/config/secrets.py`](kitchen_concierge/config/secrets.py)) integrating Google Cloud Secret Manager with local env fallback; zero hardcoded secrets (enforced by tests) |
