"""Boundary and unit tests for input, retrieval, analysis, and models."""

from __future__ import annotations

import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from pydantic import ValidationError

from code import analysis
from code.agent import _retry_delay_seconds, run_case_agent_async
from code.config import DATASET_DIR
from code.input_layer import load_requests
from code.models import AgentPlanProposal, MarketingRequest, OutputRow
from code.pre_validation import build_case_evidence_bundle


def _make_req(**overrides) -> MarketingRequest:
    base = dict(
        case_id="case_test",
        campaign_id="campaign_03",
        question="Test question",
        as_of="2026-06-05",
        decision_deadline=None,
        budget_usd=100.0,
        objective="cost_per_outcome",
        success_event="first_order",
        outcome_value_usd=None,
        incentive_cost_usd=None,
        secondary_metric="uninstall_rate",
        secondary_operator="<=",
        secondary_limit_pct=10.0,
    )
    base.update(overrides)
    return MarketingRequest(**base)


class TestCorePipeline(unittest.TestCase):
    def test_retry_delay_uses_provider_hint_and_exponential_backoff(self) -> None:
        self.assertAlmostEqual(_retry_delay_seconds("Please retry in 58.2s.", 0), 59.2)
        self.assertEqual(_retry_delay_seconds("503 UNAVAILABLE", 2), 20.0)
        self.assertEqual(_retry_delay_seconds("503 UNAVAILABLE", 8), 60.0)

    def test_invalid_agent_json_is_retried_with_schema_feedback(self) -> None:
        requests = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        bundle = build_case_evidence_bundle(requests[0])
        with self.assertRaises(ValidationError) as invalid_response:
            AgentPlanProposal.model_validate_json("C")
        corrected_proposal = AgentPlanProposal(rationale="Grounded response.")
        model_runner = AsyncMock(side_effect=[invalid_response.exception, corrected_proposal])

        async def run_agent():
            with (
                patch("code.agent.get_google_api_key"),
                patch("code.agent._run_with_model", model_runner),
            ):
                return await run_case_agent_async(bundle, model_override="test-model")

        proposal, used_model = asyncio.run(run_agent())

        self.assertEqual(proposal.rationale, "Grounded response.")
        self.assertEqual(used_model, "test-model")
        self.assertIn(
            "complete valid AgentPlanProposal JSON object",
            model_runner.call_args_list[1].args[3],
        )

    def test_daily_model_quota_switches_to_fallback(self) -> None:
        requests = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        bundle = build_case_evidence_bundle(requests[0])
        quota_error = RuntimeError("429 requests per day limit exceeded")
        fallback_proposal = AgentPlanProposal(rationale="Fallback response.")
        model_runner = AsyncMock(side_effect=[quota_error, fallback_proposal])

        async def run_agent():
            with (
                patch("code.agent.get_google_api_key"),
                patch("code.agent.get_fallback_model_name", return_value="gemma-test"),
                patch("code.agent._run_with_model", model_runner),
            ):
                return await run_case_agent_async(
                    bundle, model_override="daily-quota-test"
                )

        proposal, used_model = asyncio.run(run_agent())

        self.assertEqual(proposal.rationale, "Fallback response.")
        self.assertEqual(used_model, "gemma-test")
        self.assertEqual(
            [call.args[1] for call in model_runner.call_args_list],
            ["daily-quota-test", "gemma-test"],
        )

    def test_as_of_cutoff_and_pending_settlement(self) -> None:
        req = _make_req(as_of="2026-06-05")
        scopes = [{"scope_id": "s1", "eligible": 1, "max_spend_usd": 80.0}]
        deliveries = [{"delivery_id": "d1", "scope_id": "s1", "ad_id": "ad_1", "spend_usd": 50.0}]
        outcomes = [
            {
                "report_id": "r1",
                "delivery_id": "d1",
                "event": "first_order",
                "count": 5,
                "reported_on": "2026-06-04",
                "settles_on": None,
                "measurement_definition": "def1",
            }
        ]
        secondary = [
            {
                "report_id": "sr1",
                "delivery_id": "d1",
                "metric": "uninstall_rate",
                "numerator": None,
                "denominator": None,
                "window_days": 7,
                "reported_on": "2026-06-04",
                "settles_on": "2026-06-07",
            }
        ]
        res = analysis.compute_ad_scope_analyses(req, scopes, deliveries, outcomes, secondary, [])
        self.assertEqual(len(res), 1)
        dm = res[0].decision_metric
        self.assertEqual(dm.primary.value, 10.0)
        self.assertEqual(dm.primary.status, "confirmed")
        self.assertIsNone(dm.secondary.value)
        self.assertEqual(dm.secondary.status, "pending")
        self.assertIsNone(dm.secondary.meets_limit)
        self.assertEqual(res[0].effective_ceiling_usd, 80.0)

    def test_zero_denominator_and_ineligible_scope(self) -> None:
        req = _make_req()
        scopes = [{"scope_id": "s1", "eligible": 0, "max_spend_usd": 80.0}]
        deliveries = [{"delivery_id": "d1", "scope_id": "s1", "ad_id": "ad_1", "spend_usd": 40.0}]
        outcomes = [
            {
                "report_id": "r1",
                "delivery_id": "d1",
                "event": "first_order",
                "count": 0,
                "reported_on": "2026-06-04",
                "settles_on": None,
                "measurement_definition": None,
            }
        ]
        secondary = [
            {
                "report_id": "sr1",
                "delivery_id": "d1",
                "metric": "uninstall_rate",
                "numerator": 0,
                "denominator": 0,
                "window_days": 7,
                "reported_on": "2026-06-04",
                "settles_on": None,
            }
        ]
        res = analysis.compute_ad_scope_analyses(req, scopes, deliveries, outcomes, secondary, [])
        self.assertFalse(res[0].eligible)
        self.assertEqual(res[0].effective_ceiling_usd, 0.0)
        self.assertEqual(res[0].decision_metric.primary.status, "unavailable")
        self.assertIsNone(res[0].decision_metric.primary.value)
        self.assertEqual(res[0].decision_metric.secondary.status, "unavailable")
        self.assertIsNone(res[0].decision_metric.secondary.value)

    def test_net_value_and_ad_limit_ceiling(self) -> None:
        req = _make_req(
            objective="net_value",
            outcome_value_usd=30.0,
            incentive_cost_usd=5.0,
            budget_usd=200.0,
        )
        scopes = [{"scope_id": "s1", "eligible": 1, "max_spend_usd": 150.0}]
        deliveries = [{"delivery_id": "d1", "scope_id": "s1", "ad_id": "ad_1", "spend_usd": 50.0}]
        outcomes = [
            {
                "report_id": "r1",
                "delivery_id": "d1",
                "event": "first_order",
                "count": 4,
                "reported_on": "2026-06-04",
                "settles_on": None,
                "measurement_definition": None,
            }
        ]
        ad_limits = [
            {
                "limit_id": "lim1",
                "scope_id": "s1",
                "ad_id": "ad_1",
                "max_spend_usd": 65.0,
                "remaining_capacity": 10,
                "effective_on": "2026-06-05",
                "reported_on": "2026-06-05",
            }
        ]
        res = analysis.compute_ad_scope_analyses(req, scopes, deliveries, outcomes, [], ad_limits)
        self.assertEqual(res[0].decision_metric.primary.value, 50.0)
        self.assertEqual(res[0].effective_ceiling_usd, 65.0)
        self.assertIn("lim1", res[0].limit_ids)

    def test_output_row_forbids_unknown_keys(self) -> None:
        with self.assertRaises(ValidationError):
            OutputRow(
                case_id="c1",
                allocations=[],
                unallocated_budget_usd=0,
                decision_metrics=[],
                creative_recommendations=[],
                comparisons=[],
                evidence_refs=[],
                rationale="ok",
                unknown_extra_field=123,  # type: ignore[call-arg]
            )

    def test_proposed_comparison_missing_id_defaults_to_null(self) -> None:
        proposal = AgentPlanProposal.model_validate(
            {
                "comparisons": [
                    {
                        "status": "proposed",
                        "arms": ["current", "variant"],
                        "varied": ["opening"],
                        "held_fixed": ["audience", "placement"],
                    }
                ],
                "rationale": "Test.",
            }
        )

        self.assertIsNone(proposal.comparisons[0].comparison_id)
        self.assertIsNone(proposal.model_dump()["comparisons"][0]["comparison_id"])

    def test_sample_case_01_end_to_end_bundle(self) -> None:
        reqs = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        bundle = build_case_evidence_bundle(reqs[0])
        self.assertEqual(bundle.request.case_id, "case_01")
        self.assertEqual(len(bundle.analyses), 4)
        self.assertEqual(len(bundle.ab_test_summaries), 1)
        self.assertIn("ad-limit_01", bundle.valid_source_ids)
        self.assertIn("ab-test_01", bundle.valid_source_ids)


if __name__ == "__main__":
    unittest.main()
