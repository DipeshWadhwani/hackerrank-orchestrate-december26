"""Typed Pydantic v2 data and output models matching dataset/output_json.md."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


MetricStatus = Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
SecondaryOperator = Literal["<=", ">="]
ObjectiveType = Literal["cost_per_outcome", "net_value", "max_confirmed_outcomes"]


class StrictModel(BaseModel):
    """Base model that forbids unknown keys."""

    model_config = ConfigDict(extra="forbid")


class MarketingRequest(StrictModel):
    """Structured representation of one row from marketing_requests.csv."""

    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str | None = None
    budget_usd: float
    objective: ObjectiveType
    success_event: str
    outcome_value_usd: float | None = None
    incentive_cost_usd: float | None = None
    secondary_metric: str
    secondary_operator: SecondaryOperator
    secondary_limit_pct: float


class ScopeRef(StrictModel):
    """Scope reference inside allocations_json and decision_metrics_json."""

    scope_id: str


class AllocationItem(StrictModel):
    """Single funded placement in allocations_json."""

    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: float | int = Field(ge=0)


class PrimaryMetric(StrictModel):
    """Primary metric object inside decision_metrics_json."""

    name: str
    value: float | int | None
    unit: str
    status: MetricStatus


class SecondaryMetric(StrictModel):
    """Secondary metric object inside decision_metrics_json."""

    name: str
    value: float | int | None
    unit: str
    status: MetricStatus
    operator: SecondaryOperator
    limit: float | int
    meets_limit: bool | None
    numerator: int | None = None
    denominator: int | None = None


class DecisionMetricItem(StrictModel):
    """Single ad + scope entry in decision_metrics_json."""

    ad_variant_id: str
    scope: ScopeRef
    primary: PrimaryMetric
    secondary: SecondaryMetric
    spend_usd: float | int | None = None
    qualifying_outcomes: int | None = None


class CreativeRecommendationItem(StrictModel):
    """Single entry in creative_recommendations_json."""

    ad_variant_id: str | None
    element: str
    proposed_change: str
    reference: str | None = None
    reason: str | None = None
    source_id: str | None = None


class ComparisonItem(StrictModel):
    """Single analyzed or proposed A/B comparison in comparisons_json."""

    status: Literal["analyzed", "proposed"]
    comparison_id: str | None = None
    arms: list[str]
    varied: list[str]
    held_fixed: list[str]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: float | int | None = None
    available_for_test_usd: float | int | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None


class EvidenceRefItem(StrictModel):
    """Single provenance entry in evidence_refs_json."""

    source_id: str
    detail: str


class RankedOption(StrictModel):
    """Agent-ranked (ad_variant_id, scope_id) candidate for deterministic allocation."""

    ad_variant_id: str
    scope_id: str
    allow_if_guardrail_pending: bool = False
    pending_guardrail_justification: str | None = None


class AgentPlanProposal(StrictModel):
    """Structured plan returned by the ADK agent (Python computes final dollar amounts)."""

    ranked_options: list[RankedOption] = Field(default_factory=list)
    creative_recommendations: list[CreativeRecommendationItem] = Field(default_factory=list)
    comparisons: list[ComparisonItem] = Field(default_factory=list)
    evidence_refs: list[EvidenceRefItem] = Field(default_factory=list)
    rationale: str


class OutputRow(StrictModel):
    """Validated row ready for serialization to output.csv."""

    case_id: str
    allocations: list[AllocationItem]
    unallocated_budget_usd: float | int = Field(ge=0)
    decision_metrics: list[DecisionMetricItem]
    creative_recommendations: list[CreativeRecommendationItem]
    comparisons: list[ComparisonItem]
    evidence_refs: list[EvidenceRefItem]
    rationale: str
