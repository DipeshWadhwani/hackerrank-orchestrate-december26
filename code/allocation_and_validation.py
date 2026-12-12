"""Deterministic Allocation Engine and Independent Post-Agent Validator."""

from __future__ import annotations

from collections import defaultdict

from code.models import (
    AgentPlanProposal,
    AllocationItem,
    OutputRow,
    ScopeRef,
)
from code.pre_validation import CaseEvidenceBundle


def _clean_num(val: float) -> int | float:
    r = round(val, 2)
    return int(r) if r.is_integer() else r


def allocate_from_proposal(
    bundle: CaseEvidenceBundle,
    proposal: AgentPlanProposal,
) -> OutputRow:
    """Convert agent-ranked options into deterministic USD allocations under all caps."""
    req = bundle.request
    analysis_map = {(a.ad_id, a.scope_id): a for a in bundle.analyses}
    scope_cap_map = {
        s["scope_id"]: float(s["max_spend_usd"])
        for s in bundle.scopes
        if s.get("max_spend_usd") is not None
    }

    remaining_budget = float(req.budget_usd)
    scope_remaining: dict[str, float] = dict(scope_cap_map)
    seen_pairs: set[tuple[str, str]] = set()
    allocations: list[AllocationItem] = []

    for opt in proposal.ranked_options:
        pair = (opt.ad_variant_id, opt.scope_id)
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)

        item = analysis_map.get(pair)
        if item is None or not item.eligible or item.effective_ceiling_usd <= 0:
            continue

        sec = item.decision_metric.secondary
        if sec.meets_limit is False:
            continue  # Exclude confirmed secondary-guardrail failures
        if sec.meets_limit is None:
            if not opt.allow_if_guardrail_pending or not (opt.pending_guardrail_justification or "").strip():
                continue

        if remaining_budget <= 0:
            break

        cap = min(remaining_budget, item.effective_ceiling_usd)
        if opt.scope_id in scope_remaining:
            cap = min(cap, scope_remaining[opt.scope_id])

        if cap <= 0:
            continue

        alloc_amt = _clean_num(cap)
        allocations.append(
            AllocationItem(
                ad_variant_id=opt.ad_variant_id,
                scope=ScopeRef(scope_id=opt.scope_id),
                allocation_usd=alloc_amt,
            )
        )
        remaining_budget = round(remaining_budget - float(alloc_amt), 2)
        if opt.scope_id in scope_remaining:
            scope_remaining[opt.scope_id] = round(scope_remaining[opt.scope_id] - float(alloc_amt), 2)

    unallocated = _clean_num(max(0.0, remaining_budget))
    decision_metrics = [a.decision_metric for a in bundle.analyses]

    return OutputRow(
        case_id=req.case_id,
        allocations=allocations,
        unallocated_budget_usd=unallocated,
        decision_metrics=decision_metrics,
        creative_recommendations=proposal.creative_recommendations,
        comparisons=proposal.comparisons,
        evidence_refs=proposal.evidence_refs,
        rationale=proposal.rationale,
    )


def validate_output_row(row: OutputRow, bundle: CaseEvidenceBundle) -> list[str]:
    """Independently validate OutputRow against budget, eligibility, caps, and provenance."""
    errors: list[str] = []
    req = bundle.request
    analysis_map = {(a.ad_id, a.scope_id): a for a in bundle.analyses}
    scope_cap_map = {
        s["scope_id"]: float(s["max_spend_usd"])
        for s in bundle.scopes
        if s.get("max_spend_usd") is not None
    }

    total_alloc = sum(float(a.allocation_usd) for a in row.allocations)
    if abs((total_alloc + float(row.unallocated_budget_usd)) - float(req.budget_usd)) > 1e-4:
        errors.append(
            f"Budget mismatch: allocations ({total_alloc}) + unallocated ({row.unallocated_budget_usd}) "
            f"!= budget ({req.budget_usd})."
        )

    scope_totals: dict[str, float] = defaultdict(float)
    for alloc in row.allocations:
        pair = (alloc.ad_variant_id, alloc.scope.scope_id)
        item = analysis_map.get(pair)
        if item is None:
            errors.append(f"Allocation references unknown (ad_id, scope_id): {pair}.")
            continue
        if not item.eligible:
            errors.append(f"Allocation funds ineligible scope: {pair}.")
        if float(alloc.allocation_usd) > item.effective_ceiling_usd + 1e-4:
            errors.append(
                f"Allocation {alloc.allocation_usd} exceeds ceiling {item.effective_ceiling_usd} for {pair}."
            )
        if item.decision_metric.secondary.meets_limit is False:
            errors.append(f"Allocation funds confirmed secondary-guardrail failure: {pair}.")
        scope_totals[alloc.scope.scope_id] += float(alloc.allocation_usd)

    for sid, tot in scope_totals.items():
        if sid in scope_cap_map and tot > scope_cap_map[sid] + 1e-4:
            errors.append(f"Scope {sid} total allocation {tot} exceeds scope cap {scope_cap_map[sid]}.")

    for ref in row.evidence_refs:
        if ref.source_id not in bundle.valid_source_ids:
            errors.append(f"Cited source_id {ref.source_id!r} not in case evidence as of {req.as_of}.")

    for comp in row.comparisons:
        if comp.status == "analyzed" and comp.comparison_id not in bundle.valid_source_ids:
            errors.append(f"Analyzed comparison_id {comp.comparison_id!r} not in case evidence as of {req.as_of}.")

    return errors
