"""Google ADK Agent Layer: case-scoped tools and structured AgentPlanProposal output."""

from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

from google.adk.agents import Agent
from google.adk.runners import InMemoryRunner
from google.genai import types

from code.config import get_google_api_key, get_model_name
from code.media_inspector import inspect_media_asset
from code.models import AgentPlanProposal
from code.pre_validation import CaseEvidenceBundle


SYSTEM_INSTRUCTION = """You are a senior marketing decision analyst.
You receive a marketing request, a campaign brief, and deterministic case-scoped evidence.
Your job is to interpret the evidence using your tools and return a structured AgentPlanProposal.

Strict Rules:
1. Never invent source_ids, metric values, creative details, or delivery records.
2. Only cite source_ids returned by your tools for this case (available by as_of).
3. Respect the client's objective (cost_per_outcome, max_confirmed_outcomes, or net_value) and secondary guardrail.
4. Exclude options with confirmed secondary guardrail failures (meets_limit == false).
5. If an option has pending/unavailable secondary status, you may include it in ranked_options ONLY if you set allow_if_guardrail_pending=true and provide a clear pending_guardrail_justification (uncertainty + review trigger).
6. Do NOT invent dollar allocation amounts; Python will convert your ranked_options into exact USD allocations under deterministic ceilings.
7. When citing creative details, inspect the creative asset via inspect_creative_asset and cite exact copy, image detail, or video timestamp.
8. For completed A/B tests, set status="analyzed", use the exact comparison_id and arm IDs, and report both primary and secondary outcomes and pending status.
9. For proposed tests, set status="proposed", comparison_id=null, state arms/varied/held_fixed/decision_rule, and include estimated_cost_usd, available_for_test_usd, fits_budget, and fits_deadline when the request gives test prices or a deadline.
"""


def build_case_tools(bundle: CaseEvidenceBundle) -> list[Callable[..., Any]]:
    """Create narrow, read-only, case-scoped tools bound to CaseEvidenceBundle."""
    ads_by_id = {a["ad_id"]: a for a in bundle.ads}

    def get_case_brief_and_constraints() -> dict[str, Any]:
        """Return the marketing request parameters, campaign brief, and pre-validation warnings."""
        return {
            "request": bundle.request.model_dump(),
            "brief_content": bundle.brief["content"],
            "pre_validation_warnings": bundle.validation_warnings,
        }

    def get_validated_performance_summary() -> list[dict[str, Any]]:
        """Return deterministic primary/secondary metrics, eligibility, ceilings, and source_ids per (ad_id, scope_id)."""
        scope_map = {s["scope_id"]: s for s in bundle.scopes}
        out: list[dict[str, Any]] = []
        for a in bundle.analyses:
            sc = scope_map.get(a.scope_id, {})
            ad = ads_by_id.get(a.ad_id, {})
            out.append(
                {
                    "ad_id": a.ad_id,
                    "scope_id": a.scope_id,
                    "eligible": a.eligible,
                    "scope_details": {
                        "country": sc.get("country"),
                        "region": sc.get("region"),
                        "audience": sc.get("audience"),
                        "platform": sc.get("platform"),
                        "channel": sc.get("channel"),
                        "language": sc.get("language"),
                        "max_spend_usd": sc.get("max_spend_usd"),
                    },
                    "ad_copy": ad.get("ad_copy"),
                    "cta": ad.get("cta"),
                    "media_path": ad.get("media_path"),
                    "total_spend_usd": a.total_spend_usd,
                    "confirmed_outcomes": a.confirmed_outcomes,
                    "secondary_counts": {
                        "numerator": a.secondary_numerator,
                        "denominator": a.secondary_denominator,
                    },
                    "decision_metric": a.decision_metric.model_dump(),
                    "effective_ceiling_usd": a.effective_ceiling_usd,
                    "remaining_capacity": a.remaining_capacity,
                    "limit_ids": a.limit_ids,
                    "source_ids": a.source_ids,
                    "warnings": a.warnings,
                }
            )
        return out

    def get_completed_ab_tests() -> list[dict[str, Any]]:
        """Return completed A/B test summaries visible by as_of."""
        return bundle.ab_test_summaries

    def get_video_segment_dropoffs() -> list[dict[str, Any]]:
        """Return timestamped video segment engagement metrics visible by as_of."""
        return bundle.video_segments

    def get_peer_benchmark_ads() -> dict[str, Any]:
        """Return peer ads and peer delivery/scope context for this campaign."""
        return bundle.peer_data

    def inspect_creative_asset(ad_id: str) -> dict[str, Any]:
        """Inspect the copy, CTA, and media file (if any) for a specific ad_id in this campaign."""
        ad = ads_by_id.get(ad_id)
        if ad is None:
            return {"error": f"ad_id {ad_id!r} not found in campaign {bundle.request.campaign_id}."}
        media_info = inspect_media_asset(
            ad.get("media_path", ""),
            context_hint=f"Brand: {ad.get('brand')}, CTA: {ad.get('cta')}",
        )
        return {
            "ad_id": ad_id,
            "ad_source": ad.get("ad_source"),
            "brand": ad.get("brand"),
            "ad_copy": ad.get("ad_copy"),
            "cta": ad.get("cta"),
            "media": media_info,
        }

    return [
        get_case_brief_and_constraints,
        get_validated_performance_summary,
        get_completed_ab_tests,
        get_video_segment_dropoffs,
        get_peer_benchmark_ads,
        inspect_creative_asset,
    ]


async def run_case_agent_async(
    bundle: CaseEvidenceBundle,
    *,
    validation_feedback: str | None = None,
    usage_sink: dict[str, int] | None = None,
) -> AgentPlanProposal:
    """Run the ADK agent for one CaseEvidenceBundle and return a parsed AgentPlanProposal."""
    get_google_api_key(required=True)
    model_name = get_model_name()
    tools = build_case_tools(bundle)

    def _after_model(ctx: Any, llm_response: Any) -> Any:
        if usage_sink is not None and getattr(llm_response, "usage_metadata", None):
            um = llm_response.usage_metadata
            usage_sink["calls"] = usage_sink.get("calls", 0) + 1
            usage_sink["input_tokens"] = usage_sink.get("input_tokens", 0) + int(
                getattr(um, "prompt_token_count", 0) or 0
            )
            usage_sink["output_tokens"] = usage_sink.get("output_tokens", 0) + int(
                getattr(um, "candidates_token_count", 0) or 0
            )
        return None

    agent = Agent(
        name="marketing_decision_agent",
        model=model_name,
        instruction=SYSTEM_INSTRUCTION,
        tools=tools,
        output_schema=AgentPlanProposal,
        after_model_callback=_after_model,
    )

    runner = InMemoryRunner(agent=agent, app_name="marketing_decision_app")
    session = await runner.session_service.create_session(
        app_name="marketing_decision_app", user_id="pipeline"
    )

    prompt = (
        f"Analyze case_id={bundle.request.case_id} (campaign_id={bundle.request.campaign_id}, "
        f"as_of={bundle.request.as_of}). Call your tools to inspect the brief, validated metrics, "
        f"A/B tests, and any relevant creatives, then return the AgentPlanProposal."
    )
    if validation_feedback:
        prompt += f"\n\nPrevious attempt failed validation. Fix these issues:\n{validation_feedback}"

    content = types.Content(role="user", parts=[types.Part(text=prompt)])
    final_text = ""
    async for event in runner.run_async(
        user_id="pipeline", session_id=session.id, new_message=content
    ):
        if event.is_final_response() and event.content and event.content.parts:
            final_text = "".join(p.text or "" for p in event.content.parts)

    return AgentPlanProposal.model_validate_json(final_text)


def run_case_agent(
    bundle: CaseEvidenceBundle,
    *,
    validation_feedback: str | None = None,
    usage_sink: dict[str, int] | None = None,
) -> AgentPlanProposal:
    """Synchronous wrapper around run_case_agent_async."""
    return asyncio.run(
        run_case_agent_async(
            bundle, validation_feedback=validation_feedback, usage_sink=usage_sink
        )
    )
