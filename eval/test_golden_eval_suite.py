"""Automated pytest wrapper validating ADK golden dataset schemas and regression invariants."""

from __future__ import annotations

from eval.run_evals import run_offline_golden_suite, validate_golden_dataset_schemas


def test_golden_evalset_and_config_parse_with_adk_schemas() -> None:
    eval_set, eval_config = validate_golden_dataset_schemas()
    assert eval_set.eval_set_id == "kitchen_concierge_golden_v1"
    assert len(eval_set.eval_cases) >= 6
    assert "tool_trajectory_avg_score" in eval_config.criteria


def test_all_offline_golden_regression_cases_pass() -> None:
    outcomes = run_offline_golden_suite()
    failures = [o for o in outcomes if not o.passed]
    assert not failures, f"Golden eval regressions detected: {failures}"
