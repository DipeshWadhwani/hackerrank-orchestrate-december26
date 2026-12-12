"""Deterministic Analysis Layer: metric calculations, ceilings, and A/B test pairing."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from code.models import (
    DecisionMetricItem,
    MarketingRequest,
    MetricStatus,
    PrimaryMetric,
    ScopeRef,
    SecondaryMetric,
)


@dataclass
class AdScopeAnalysis:
    """Computed metrics, ceilings, and provenance for one (ad_id, scope_id) pair."""

    ad_id: str
    scope_id: str
    eligible: bool
    total_spend_usd: float
    delivery_ids: list[str]
    confirmed_outcomes: int | None
    secondary_numerator: int | None
    secondary_denominator: int | None
    decision_metric: DecisionMetricItem
    effective_ceiling_usd: float
    remaining_capacity: int | None
    limit_ids: list[str] = field(default_factory=list)
    source_ids: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def latest_reports_by_delivery(
    reports: list[dict[str, Any]], key_field: str
) -> dict[tuple[str, str], dict[str, Any]]:
    """Keep the latest report (by reported_on, then report_id) per (delivery_id, key_field)."""
    latest: dict[tuple[str, str], dict[str, Any]] = {}
    for row in reports:
        key = (row["delivery_id"], row[key_field])
        prev = latest.get(key)
        if prev is None or (row["reported_on"], row["report_id"]) > (
            prev["reported_on"],
            prev["report_id"],
        ):
            latest[key] = row
    return latest


def _check_meets_limit(value: float, operator: str, limit: float) -> bool:
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    raise ValueError(f"Unsupported secondary operator: {operator!r}")


def _compute_primary_metric(
    request: MarketingRequest,
    total_spend: float,
    outcome_rows: list[dict[str, Any]],
) -> tuple[PrimaryMetric, int | None, list[str]]:
    """Compute primary metric and status from matching outcome_reports."""
    warnings: list[str] = []
    unit = "count" if request.objective == "max_confirmed_outcomes" else "USD"

    if not outcome_rows:
        return (
            PrimaryMetric(
                name=request.objective,
                value=None,
                unit=unit,
                status="unavailable",
            ),
            None,
            ["No matching outcome reports available by as_of."],
        )

    # Check measurement_definition compatibility when pooling multiple deliveries
    defs = {r["measurement_definition"] for r in outcome_rows if r.get("measurement_definition")}
    if len(defs) > 1:
        warnings.append(f"Multiple outcome measurement definitions in pool: {sorted(defs)}")

    has_pending = any(
        r["count"] is None or (r.get("settles_on") is not None and r["settles_on"] > request.as_of)
        for r in outcome_rows
    )
    if has_pending:
        return (
            PrimaryMetric(
                name=request.objective,
                value=None,
                unit=unit,
                status="pending",
            ),
            None,
            warnings,
        )

    confirmed_outcomes = sum(int(r["count"]) for r in outcome_rows)

    if request.objective == "cost_per_outcome":
        if confirmed_outcomes == 0:
            return (
                PrimaryMetric(
                    name=request.objective,
                    value=None,
                    unit="USD",
                    status="unavailable",
                ),
                0,
                warnings + ["Zero confirmed outcomes (zero denominator for cost_per_outcome)."],
            )
        val = round(total_spend / confirmed_outcomes, 2)
        return (
            PrimaryMetric(name=request.objective, value=val, unit="USD", status="confirmed"),
            confirmed_outcomes,
            warnings,
        )

    if request.objective == "max_confirmed_outcomes":
        return (
            PrimaryMetric(
                name=request.objective,
                value=confirmed_outcomes,
                unit="count",
                status="confirmed",
            ),
            confirmed_outcomes,
            warnings,
        )

    # net_value
    if request.outcome_value_usd is None:
        return (
            PrimaryMetric(
                name=request.objective,
                value=None,
                unit="USD",
                status="unavailable",
            ),
            confirmed_outcomes,
            warnings + ["outcome_value_usd not provided in CSV (check request text for terms)."],
        )
    incentive = request.incentive_cost_usd or 0.0
    net_val = round(
        (confirmed_outcomes * request.outcome_value_usd)
        - total_spend
        - (confirmed_outcomes * incentive),
        2,
    )
    return (
        PrimaryMetric(name=request.objective, value=net_val, unit="USD", status="confirmed"),
        confirmed_outcomes,
        warnings,
    )


def _compute_secondary_metric(
    request: MarketingRequest,
    sec_rows: list[dict[str, Any]],
) -> tuple[SecondaryMetric, int | None, int | None, list[str]]:
    """Compute secondary metric from pooled numerator/denominator counts."""
    warnings: list[str] = []
    base_kwargs: dict[str, Any] = {
        "name": request.secondary_metric,
        "unit": "percent",
        "operator": request.secondary_operator,
        "limit": request.secondary_limit_pct,
    }

    if not sec_rows:
        return (
            SecondaryMetric(**base_kwargs, value=None, status="unavailable", meets_limit=None),
            None,
            None,
            ["No matching secondary reports available by as_of."],
        )

    windows = {r["window_days"] for r in sec_rows}
    if len(windows) > 1:
        warnings.append(f"Multiple secondary window_days in pool: {sorted(windows)}")

    has_pending = any(
        r["numerator"] is None
        or r["denominator"] is None
        or (r.get("settles_on") is not None and r["settles_on"] > request.as_of)
        for r in sec_rows
    )
    if has_pending:
        return (
            SecondaryMetric(**base_kwargs, value=None, status="pending", meets_limit=None),
            None,
            None,
            warnings,
        )

    total_num = sum(int(r["numerator"]) for r in sec_rows)
    total_den = sum(int(r["denominator"]) for r in sec_rows)
    if total_den == 0:
        return (
            SecondaryMetric(**base_kwargs, value=None, status="unavailable", meets_limit=None),
            total_num,
            0,
            warnings + ["Zero denominator in secondary metric."],
        )

    pct = round((total_num / total_den) * 100.0, 2)
    meets = _check_meets_limit(pct, request.secondary_operator, request.secondary_limit_pct)
    return (
        SecondaryMetric(**base_kwargs, value=pct, status="confirmed", meets_limit=meets),
        total_num,
        total_den,
        warnings,
    )


def compute_ad_scope_analyses(
    request: MarketingRequest,
    scopes: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    outcome_reports: list[dict[str, Any]],
    secondary_reports: list[dict[str, Any]],
    ad_limits: list[dict[str, Any]],
) -> list[AdScopeAnalysis]:
    """Compute deterministic metrics and ceilings for all (ad_id, scope_id) pairs."""
    scope_by_id = {s["scope_id"]: s for s in scopes}
    latest_outcomes = latest_reports_by_delivery(outcome_reports, "event")
    latest_secondary = latest_reports_by_delivery(secondary_reports, "metric")

    # Group deliveries by (ad_id, scope_id)
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for d in deliveries:
        grouped[(d["ad_id"], d["scope_id"])].append(d)

    # Index latest ad_limit per (scope_id, ad_id)
    latest_limit: dict[tuple[str, str], dict[str, Any]] = {}
    for lim in ad_limits:
        key = (lim["scope_id"], lim["ad_id"])
        if key not in latest_limit:  # retrieval orders DESC by effective_on, reported_on, limit_id
            latest_limit[key] = lim

    results: list[AdScopeAnalysis] = []
    for (ad_id, scope_id), dels in sorted(grouped.items()):
        scope = scope_by_id.get(scope_id)
        if scope is None:
            continue

        eligible = bool(scope["eligible"] == 1)
        total_spend = sum(float(d["spend_usd"]) for d in dels)
        del_ids = [d["delivery_id"] for d in dels]

        out_rows = [
            latest_outcomes[(did, request.success_event)]
            for did in del_ids
            if (did, request.success_event) in latest_outcomes
        ]
        sec_rows = [
            latest_secondary[(did, request.secondary_metric)]
            for did in del_ids
            if (did, request.secondary_metric) in latest_secondary
        ]

        primary, confirmed_outcomes, p_warn = _compute_primary_metric(request, total_spend, out_rows)
        secondary, sec_num, sec_den, s_warn = _compute_secondary_metric(request, sec_rows)

        # Effective ceiling
        ceiling = float(request.budget_usd) if eligible else 0.0
        if eligible and scope.get("max_spend_usd") is not None:
            ceiling = min(ceiling, float(scope["max_spend_usd"]))

        lim = latest_limit.get((scope_id, ad_id))
        limit_ids: list[str] = []
        rem_cap: int | None = None
        if lim is not None:
            limit_ids.append(lim["limit_id"])
            rem_cap = lim.get("remaining_capacity")
            if eligible and lim.get("max_spend_usd") is not None:
                ceiling = min(ceiling, float(lim["max_spend_usd"]))

        source_ids = (
            del_ids
            + [r["report_id"] for r in out_rows]
            + [r["report_id"] for r in sec_rows]
            + limit_ids
        )

        results.append(
            AdScopeAnalysis(
                ad_id=ad_id,
                scope_id=scope_id,
                eligible=eligible,
                total_spend_usd=round(total_spend, 2),
                delivery_ids=del_ids,
                confirmed_outcomes=confirmed_outcomes,
                secondary_numerator=sec_num,
                secondary_denominator=sec_den,
                decision_metric=DecisionMetricItem(
                    ad_variant_id=ad_id,
                    scope=ScopeRef(scope_id=scope_id),
                    primary=primary,
                    secondary=secondary,
                ),
                effective_ceiling_usd=round(max(0.0, ceiling), 2),
                remaining_capacity=rem_cap,
                limit_ids=limit_ids,
                source_ids=source_ids,
                warnings=p_warn + s_warn,
            )
        )

    return results


def summarize_ab_tests(
    request: MarketingRequest,
    ab_rows: list[dict[str, Any]],
    deliveries: list[dict[str, Any]],
    outcome_reports: list[dict[str, Any]],
    secondary_reports: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Summarize completed A/B comparisons with per-arm primary & secondary metrics."""
    if not ab_rows:
        return []

    del_by_id = {d["delivery_id"]: d for d in deliveries}
    latest_outcomes = latest_reports_by_delivery(outcome_reports, "event")
    latest_secondary = latest_reports_by_delivery(secondary_reports, "metric")

    by_comp: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in ab_rows:
        by_comp[row["comparison_id"]].append(row)

    summaries: list[dict[str, Any]] = []
    for comp_id, rows in sorted(by_comp.items()):
        arms: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in rows:
            arms[r["arm_id"]].append(r)

        arm_summaries: list[dict[str, Any]] = []
        for arm_id, arm_rows in sorted(arms.items()):
            del_ids = [r["delivery_id"] for r in arm_rows]
            dels = [del_by_id[did] for did in del_ids if did in del_by_id]
            spend = sum(float(d["spend_usd"]) for d in dels)
            out_rows = [
                latest_outcomes[(did, request.success_event)]
                for did in del_ids
                if (did, request.success_event) in latest_outcomes
            ]
            sec_rows = [
                latest_secondary[(did, request.secondary_metric)]
                for did in del_ids
                if (did, request.secondary_metric) in latest_secondary
            ]
            primary, outcomes, _ = _compute_primary_metric(request, spend, out_rows)
            secondary, sec_num, sec_den, _ = _compute_secondary_metric(request, sec_rows)
            arm_summaries.append(
                {
                    "arm_id": arm_id,
                    "ad_ids": sorted({d["ad_id"] for d in dels}),
                    "delivery_ids": del_ids,
                    "spend_usd": round(spend, 2),
                    "confirmed_outcomes": outcomes,
                    "primary": primary.model_dump(),
                    "secondary": secondary.model_dump(),
                    "secondary_counts": {"numerator": sec_num, "denominator": sec_den},
                    "changed_element": arm_rows[0]["changed_element"],
                    "held_fixed": arm_rows[0]["held_fixed"],
                    "assignment_method": arm_rows[0]["assignment_method"],
                }
            )

        summaries.append(
            {
                "comparison_id": comp_id,
                "reported_on": rows[0]["reported_on"],
                "arms": arm_summaries,
            }
        )
    return summaries
