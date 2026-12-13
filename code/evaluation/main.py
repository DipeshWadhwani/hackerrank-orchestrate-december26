"""Independent Evaluator for Marketing Decision Agent outputs.

Checks three required dimensions per scored case_id:
1. Evidence: all cited source_ids and analyzed comparison_ids exist in case evidence <= as_of.
2. Reasoning: decision_metrics match deterministic Python calculations and statuses.
3. Decision: allocations respect eligibility, budget arithmetic, scope/ad caps, and secondary guardrails.

Optionally compares against a worked reference CSV (e.g., dataset/sample_output.csv)
and supports --partial when evaluating subset experiments like code/test_sample_10.csv.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

from code.allocation_and_validation import validate_output_row
from code.config import DATASET_DIR, EVALUATION_DIR, OUTPUT_CSV_PATH
from code.input_layer import load_requests
from code.models import (
    AllocationItem,
    ComparisonItem,
    CreativeRecommendationItem,
    DecisionMetricItem,
    EvidenceRefItem,
    OutputRow,
)
from code.output_writer import CSV_HEADER
from code.pre_validation import build_case_evidence_bundle


def _parse_row(raw: dict[str, str]) -> OutputRow:
    return OutputRow(
        case_id=raw["case_id"],
        allocations=[AllocationItem(**x) for x in json.loads(raw["allocations_json"])],
        unallocated_budget_usd=float(raw["unallocated_budget_usd"]),
        decision_metrics=[DecisionMetricItem(**x) for x in json.loads(raw["decision_metrics_json"])],
        creative_recommendations=[
            CreativeRecommendationItem(**x) for x in json.loads(raw["creative_recommendations_json"])
        ],
        comparisons=[ComparisonItem(**x) for x in json.loads(raw["comparisons_json"])],
        evidence_refs=[EvidenceRefItem(**x) for x in json.loads(raw["evidence_refs_json"])],
        rationale=raw["rationale"],
    )


def _norm_allocs(allocs: list[AllocationItem]) -> list[tuple[str, str, float]]:
    return sorted((a.ad_variant_id, a.scope.scope_id, float(a.allocation_usd)) for a in allocs)


def evaluate_file(
    requests_path: Path,
    output_path: Path,
    report_path: Path,
    *,
    reference_path: Path | None = None,
    partial: bool = False,
) -> tuple[int, int]:
    """Evaluate output_path against requests_path and write one verdict per case_id."""
    requests = load_requests(requests_path)
    req_by_id = {r.case_id: r for r in requests}

    with output_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != CSV_HEADER:
            raise ValueError(f"Header mismatch: got {reader.fieldnames}, expected {CSV_HEADER}")
        raw_rows = {row["case_id"]: row for row in reader}

    ref_rows: dict[str, dict[str, str]] = {}
    if reference_path is not None and reference_path.exists():
        with reference_path.open("r", encoding="utf-8", newline="") as f:
            ref_rows = {row["case_id"]: row for row in csv.DictReader(f)}

    target_ids = [cid for cid in req_by_id if (not partial or cid in raw_rows)]

    verdicts: list[tuple[str, str, str]] = []
    passed = 0
    failed = 0
    ref_alloc_matches = 0
    ref_compared = 0

    for case_id in target_ids:
        req = req_by_id[case_id]
        if case_id not in raw_rows:
            failed += 1
            verdicts.append((case_id, "FAIL", "Missing case_id in output CSV."))
            continue

        bundle = build_case_evidence_bundle(req)
        try:
            parsed = _parse_row(raw_rows[case_id])
        except Exception as exc:
            failed += 1
            verdicts.append((case_id, "FAIL", f"Schema error: {exc}"))
            continue

        errors = validate_output_row(parsed, bundle)

        # Reasoning check: verify decision_metrics values/statuses match deterministic analysis
        det_map = {(a.ad_id, a.scope_id): a.decision_metric for a in bundle.analyses}
        for dm in parsed.decision_metrics:
            key = (dm.ad_variant_id, dm.scope.scope_id)
            if key in det_map:
                expected = det_map[key]
                if dm.primary.status != expected.primary.status:
                    errors.append(
                        f"Primary status mismatch for {key}: got {dm.primary.status}, expected {expected.primary.status}"
                    )
                if dm.secondary.status != expected.secondary.status:
                    errors.append(
                        f"Secondary status mismatch for {key}: got {dm.secondary.status}, expected {expected.secondary.status}"
                    )

        ref_note = ""
        if case_id in ref_rows:
            ref_compared += 1
            ref_parsed = _parse_row(ref_rows[case_id])
            alloc_match = _norm_allocs(parsed.allocations) == _norm_allocs(ref_parsed.allocations)
            if alloc_match:
                ref_alloc_matches += 1
            ref_note = (
                f" | ref_alloc_match={alloc_match} "
                f"(unalloc got={parsed.unallocated_budget_usd}, ref={ref_parsed.unallocated_budget_usd})"
            )

        if errors:
            failed += 1
            verdicts.append((case_id, "FAIL", "; ".join(errors) + ref_note))
        else:
            passed += 1
            verdicts.append(
                (
                    case_id,
                    "PASS",
                    f"Evidence ({len(parsed.evidence_refs)} refs), metrics ({len(parsed.decision_metrics)}), "
                    f"and budget (${req.budget_usd}) constraints verified as of {req.as_of}.{ref_note}",
                )
            )

    lines = [
        "# Evaluation Report",
        "",
        f"- **Requests Evaluated:** {len(target_ids)} (partial={partial})",
        f"- **Passed:** {passed}",
        f"- **Failed:** {failed}",
    ]
    if ref_compared > 0:
        lines.append(f"- **Reference Allocation Exact Matches:** {ref_alloc_matches} / {ref_compared}")
    lines.extend(
        [
            "",
            "| case_id | verdict | details |",
            "| --- | --- | --- |",
        ]
    )
    for cid, verdict, details in verdicts:
        safe_details = details.replace("|", "\\|").replace("\n", " ")
        lines.append(f"| {cid} | {verdict} | {safe_details} |")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return passed, failed


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Marketing Decision Agent output CSV.")
    parser.add_argument("--requests", type=Path, default=DATASET_DIR / "marketing_requests.csv")
    parser.add_argument("--output", type=Path, default=OUTPUT_CSV_PATH)
    parser.add_argument("--report", type=Path, default=EVALUATION_DIR / "evaluation.md")
    parser.add_argument(
        "--reference",
        type=Path,
        default=None,
        help="Optional reference CSV (e.g., dataset/sample_output.csv) for allocation comparison.",
    )
    parser.add_argument(
        "--partial",
        action="store_true",
        help="Evaluate only case_ids present in --output (for subset experiments).",
    )
    args = parser.parse_args()

    passed, failed = evaluate_file(
        args.requests,
        args.output,
        args.report,
        reference_path=args.reference,
        partial=args.partial,
    )
    print(f"Evaluation complete: {passed} PASS, {failed} FAIL. Report: {args.report}")


if __name__ == "__main__":
    main()
