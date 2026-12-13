"""Google ADK Agent Layer: compact context, optional creative/peer tools, rate-limited & fallback-aware."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import deque
from typing import Any, Callable

from google.adk.agents import Agent
from google.adk.runners import InMemoryRunner
from google.genai import types
from pydantic import ValidationError

from code.config import (
    MODEL_LIMITS,
    get_fallback_model_name,
    get_google_api_key,
    get_model_name,
)
from code.media_inspector import inspect_media_asset
from code.models import AgentPlanProposal
from code.pre_validation import CaseEvidenceBundle


SYSTEM_INSTRUCTION = """You are a senior marketing decision analyst.
You are given the marketing request, campaign brief, deterministic performance summary, completed A/B tests, and video segment metrics directly in the prompt.
Only call inspect_creative_asset or get_peer_benchmark_ads if creative details or peer benchmarks are needed for the question.

Strict Rules:
1. Never invent source_ids, metric values, creative details, or delivery records.
2. Only cite source_ids present in the provided case evidence (available by as_of).
3. Respect the client's objective (cost_per_outcome, max_confirmed_outcomes, or net_value) and secondary guardrail.
4. Exclude options with confirmed secondary guardrail failures (meets_limit == false).
5. If an option has pending/unavailable secondary status, include it in ranked_options ONLY if you set allow_if_guardrail_pending=true and provide pending_guardrail_justification (uncertainty + review trigger).
6. Do NOT invent dollar allocation amounts; Python computes exact USD allocations from your ranked_options under deterministic ceilings.
7. For completed A/B tests, set status="analyzed", use exact comparison_id and arm IDs, and report both primary and secondary outcomes and pending status.
8. For proposed tests, set status="proposed", comparison_id=null, state arms/varied/held_fixed/decision_rule, and include estimated_cost_usd, available_for_test_usd, fits_budget, and fits_deadline when the request gives test prices or a deadline.
"""


class RateLimiter:
    """Simple sliding-window RPM + TPM limiter per model."""

    def __init__(self) -> None:
        self._call_times: dict[str, deque[float]] = {}
        self._token_events: dict[str, deque[tuple[float, int]]] = {}
        self._daily_calls: dict[str, int] = {}
        self._exhausted: set[str] = set()
        self._lock = asyncio.Lock()

    def mark_exhausted(self, model_name: str) -> None:
        self._exhausted.add(model_name)

    def rpd_exhausted(self, model_name: str) -> bool:
        if model_name in self._exhausted:
            return True
        lim = MODEL_LIMITS.get(model_name, {})
        rpd = lim.get("rpd")
        if rpd is None:
            return False
        return self._daily_calls.get(model_name, 0) >= rpd

    async def acquire(self, model_name: str, est_tokens: int = 4000) -> None:
        lim = MODEL_LIMITS.get(model_name, {"rpm": 15, "tpm": 200_000})
        rpm = lim["rpm"]
        tpm = lim["tpm"]

        while True:
            async with self._lock:
                times = self._call_times.setdefault(model_name, deque())
                toks = self._token_events.setdefault(model_name, deque())
                now = time.monotonic()
                while times and now - times[0] >= 62.0:
                    times.popleft()
                while toks and now - toks[0][0] >= 62.0:
                    toks.popleft()

                used_tokens = sum(t for _, t in toks)
                rpm_ok = len(times) < rpm
                tpm_ok = (used_tokens + est_tokens) <= tpm or len(toks) == 0

                if rpm_ok and tpm_ok:
                    times.append(now)
                    toks.append((now, est_tokens))
                    self._daily_calls[model_name] = self._daily_calls.get(model_name, 0) + 1
                    return

                wait_s = 2.0
                if not rpm_ok and times:
                    wait_s = max(wait_s, 62.0 - (now - times[0]))
                if not tpm_ok and toks:
                    wait_s = max(wait_s, 62.0 - (now - toks[0][0]))
            await asyncio.sleep(min(wait_s, 15.0))


_RATE_LIMITER = RateLimiter()
_RETRY_AFTER_PATTERN = re.compile(r"retry in ([\d.]+)\s*s", re.IGNORECASE)
MAX_MODEL_ATTEMPTS = 7


def _retry_delay_seconds(message: str, attempt: int) -> float:
    """Honor provider retry hints, with capped exponential backoff otherwise."""
    retry_after = _RETRY_AFTER_PATTERN.search(message)
    if retry_after:
        return min(float(retry_after.group(1)) + 1.0, 120.0)
    return min(5.0 * (2**attempt), 60.0)


def _schema_validation_feedback(error: ValidationError) -> str:
    errors = error.errors(include_input=False, include_url=False)
    details = "; ".join(
        f"{'.'.join(str(part) for part in item['loc']) or 'response'}: {item['msg']}"
        for item in errors
    )
    return (
        f"Your previous response was invalid: {details}. "
        "Return a complete valid AgentPlanProposal JSON object only; do not include prose. "
        "For every comparison, include comparison_id explicitly and use null for proposed tests."
    )


def build_case_tools(bundle: CaseEvidenceBundle) -> list[Callable[..., Any]]:
    """Create only the optional on-demand tools (creative inspection & peer benchmarks)."""
    ads_by_id = {a["ad_id"]: a for a in bundle.ads}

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

    return [inspect_creative_asset, get_peer_benchmark_ads]


def _build_compact_context(bundle: CaseEvidenceBundle) -> str:
    """Build a compact JSON context string to minimize input tokens and avoid extra tool calls."""
    scope_map = {s["scope_id"]: s for s in bundle.scopes}
    ads_by_id = {a["ad_id"]: a for a in bundle.ads}

    perf = []
    for a in bundle.analyses:
        sc = scope_map.get(a.scope_id, {})
        ad = ads_by_id.get(a.ad_id, {})
        perf.append(
            {
                "ad_id": a.ad_id,
                "scope_id": a.scope_id,
                "eligible": a.eligible,
                "region": sc.get("region"),
                "platform": sc.get("platform"),
                "language": sc.get("language"),
                "ceiling_usd": a.effective_ceiling_usd,
                "remaining_capacity": a.remaining_capacity,
                "spend_usd": a.total_spend_usd,
                "outcomes": a.confirmed_outcomes,
                "sec_counts": [a.secondary_numerator, a.secondary_denominator],
                "primary": a.decision_metric.primary.model_dump(),
                "secondary": a.decision_metric.secondary.model_dump(),
                "ad_copy": ad.get("ad_copy"),
                "cta": ad.get("cta"),
                "media_path": ad.get("media_path"),
                "source_ids": a.source_ids,
            }
        )

    payload = {
        "request": bundle.request.model_dump(),
        "brief": bundle.brief["content"],
        "performance": perf,
        "ab_tests": bundle.ab_test_summaries,
        "video_segments": bundle.video_segments,
        "warnings": bundle.validation_warnings,
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


async def _run_with_model(
    bundle: CaseEvidenceBundle,
    model_name: str,
    context_json: str,
    validation_feedback: str | None,
    usage_sink: dict[str, int] | None,
) -> AgentPlanProposal:
    tools = build_case_tools(bundle)
    est_tokens = max(1500, len(context_json) // 4 + 800)

    def _before_model(ctx: Any, llm_request: Any) -> Any:
        # Synchronous gate is handled before runner.run_async; keep hook lightweight.
        return None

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

    await _RATE_LIMITER.acquire(model_name, est_tokens=est_tokens)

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
        f"Analyze the following validated case evidence and return an AgentPlanProposal.\n"
        f"Evidence:\n{context_json}"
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


async def run_case_agent_async(
    bundle: CaseEvidenceBundle,
    *,
    validation_feedback: str | None = None,
    usage_sink: dict[str, int] | None = None,
    model_override: str | None = None,
) -> tuple[AgentPlanProposal, str]:
    """Run the ADK agent with rate limiting and automatic fallback to Gemma 4 31B on quota limits."""
    get_google_api_key(required=True)
    primary_model = model_override or get_model_name()
    fallback_model = get_fallback_model_name()
    context_json = _build_compact_context(bundle)

    candidates = [primary_model] if _RATE_LIMITER.rpd_exhausted(primary_model) is False else []
    if fallback_model not in candidates:
        candidates.append(fallback_model)

    last_exc: Exception | None = None
    for model_name in candidates:
        schema_retries = 0
        feedback = validation_feedback
        for attempt in range(MAX_MODEL_ATTEMPTS):
            try:
                proposal = await _run_with_model(
                    bundle, model_name, context_json, feedback, usage_sink
                )
                return proposal, model_name
            except Exception as exc:
                last_exc = exc
                if isinstance(exc, ValidationError):
                    print(
                        f"[{bundle.request.case_id}] {model_name} response did not match "
                        "AgentPlanProposal; retrying with schema feedback.",
                        flush=True,
                    )
                    if schema_retries >= 1:
                        break
                    schema_feedback = _schema_validation_feedback(exc)
                    feedback = f"{feedback}\n\n{schema_feedback}" if feedback else schema_feedback
                    schema_retries += 1
                    continue

                msg = str(exc).lower()
                if any(k in msg for k in ("429", "503", "resource_exhausted", "unavailable", "quota", "rate")):
                    if "perday" in msg or "per day" in msg or "daily" in msg:
                        _RATE_LIMITER.mark_exhausted(model_name)
                        break
                    if attempt + 1 < MAX_MODEL_ATTEMPTS:
                        await asyncio.sleep(_retry_delay_seconds(msg, attempt))
                    continue
                raise

    raise RuntimeError(f"All candidate models failed for {bundle.request.case_id}: {last_exc}")


def run_case_agent(
    bundle: CaseEvidenceBundle,
    *,
    validation_feedback: str | None = None,
    usage_sink: dict[str, int] | None = None,
    model_override: str | None = None,
) -> tuple[AgentPlanProposal, str]:
    """Synchronous wrapper around run_case_agent_async."""
    return asyncio.run(
        run_case_agent_async(
            bundle,
            validation_feedback=validation_feedback,
            usage_sink=usage_sink,
            model_override=model_override,
        )
    )
