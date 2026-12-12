"""Pre-Agent Validation Layer: assemble and validate a case-scoped evidence bundle."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from code import analysis, input_layer, retrieval
from code.models import MarketingRequest


@dataclass
class CaseEvidenceBundle:
    """Validated, case-scoped evidence bundle ready for the ADK agent and allocator."""

    request: MarketingRequest
    brief: dict[str, str]
    scopes: list[dict[str, Any]]
    ads: list[dict[str, Any]]
    deliveries: list[dict[str, Any]]
    analyses: list[analysis.AdScopeAnalysis]
    ab_test_summaries: list[dict[str, Any]]
    video_segments: list[dict[str, Any]]
    peer_data: dict[str, Any]
    valid_source_ids: set[str] = field(default_factory=set)
    validation_warnings: list[str] = field(default_factory=list)


def build_case_evidence_bundle(request: MarketingRequest) -> CaseEvidenceBundle:
    """Retrieve, analyze, and pre-validate all evidence for one MarketingRequest."""
    brief = input_layer.get_campaign_brief(request.campaign_id)
    scopes = retrieval.get_case_scopes(request.case_id)
    scope_ids = [s["scope_id"] for s in scopes]

    deliveries = retrieval.get_deliveries_for_scopes(scope_ids, request.as_of)
    del_ids = [d["delivery_id"] for d in deliveries]
    ad_ids = sorted({d["ad_id"] for d in deliveries})

    ads = retrieval.get_campaign_ads(request.campaign_id)
    ads_by_id = {a["ad_id"]: a for a in ads}

    outcome_reports = retrieval.get_outcome_reports(del_ids, request.as_of)
    secondary_reports = retrieval.get_secondary_reports(del_ids, request.as_of)
    ad_limits = retrieval.get_ad_limits(scope_ids, ad_ids, request.as_of)
    ab_rows = retrieval.get_ab_tests(del_ids, request.as_of)
    video_segments = retrieval.get_video_segments(del_ids, request.as_of)
    peer_data = retrieval.get_peer_scopes_and_deliveries(request.campaign_id, request.as_of)

    analyses = analysis.compute_ad_scope_analyses(
        request=request,
        scopes=scopes,
        deliveries=deliveries,
        outcome_reports=outcome_reports,
        secondary_reports=secondary_reports,
        ad_limits=ad_limits,
    )
    ab_test_summaries = analysis.summarize_ab_tests(
        request=request,
        ab_rows=ab_rows,
        deliveries=deliveries,
        outcome_reports=outcome_reports,
        secondary_reports=secondary_reports,
    )

    warnings: list[str] = []
    if not scopes:
        warnings.append(f"No case_scopes found for case_id={request.case_id}.")
    if not deliveries:
        warnings.append(f"No deliveries found by as_of={request.as_of}.")
    for d in deliveries:
        if d["ad_id"] not in ads_by_id:
            warnings.append(f"Delivery {d['delivery_id']} references unknown ad_id {d['ad_id']}.")
    for item in analyses:
        warnings.extend(item.warnings)

    # Collect all valid source IDs visible by as_of for post-agent provenance checks
    valid_source_ids: set[str] = {
        request.case_id,
        request.campaign_id,
    }
    valid_source_ids.update(s["scope_id"] for s in scopes)
    valid_source_ids.update(a["ad_id"] for a in ads)
    valid_source_ids.update(d["delivery_id"] for d in deliveries)
    valid_source_ids.update(r["report_id"] for r in outcome_reports)
    valid_source_ids.update(r["report_id"] for r in secondary_reports)
    valid_source_ids.update(l["limit_id"] for l in ad_limits)
    valid_source_ids.update(t["comparison_id"] for t in ab_rows)
    valid_source_ids.update(v["segment_report_id"] for v in video_segments)
    valid_source_ids.update(d["delivery_id"] for d in peer_data.get("peer_deliveries", []))
    valid_source_ids.update(s["scope_id"] for s in peer_data.get("peer_scopes", []))

    return CaseEvidenceBundle(
        request=request,
        brief=brief,
        scopes=scopes,
        ads=ads,
        deliveries=deliveries,
        analyses=analyses,
        ab_test_summaries=ab_test_summaries,
        video_segments=video_segments,
        peer_data=peer_data,
        valid_source_ids=valid_source_ids,
        validation_warnings=warnings,
    )
