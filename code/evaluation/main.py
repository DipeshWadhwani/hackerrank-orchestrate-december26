"""Independent Evaluator for Marketing Decision Agent outputs."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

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


def evaluate_file(requests_path: Path, output_path: Path, report_path: Path) -> tuple[int, int]:
    """Evaluate output_path against requests_path and write one verdict per case_id."""
    requests = load_requests(requests_path)
    req_by_id = {r.case_id: r for r in requests}

    with output_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != CSV_HEADER:
            raise ValueError(f"Header mismatch: got {reader.fieldnames}, expected {CSV_HEADER}")
        raw_rows = {row["case_id"]: row for row in reader}

    verdicts: list[tuple[str, str, str]] = []
    passed = 0
    failed = 0

    for case_id, req in req_by_id.items():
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

        if errors:
            failed += 1
            verdicts.append((case_id, "FAIL", "; ".join(errors)))
        else:
            passed += 1
            verdicts.append(
                (
                    case_id,
                    "PASS",
                    f"Evidence ({len(parsed.evidence_refs)} refs), metrics ({len(parsed.decision_metrics)}), "
                    f"and budget (${req.budget_usd}) constraints verified as of {req.as_of}.",
                )
            )

    lines = [
        "# Evaluation Report",
        "",
        f"- **Requests:** {len(req_by_id)}",
        f"- **Passed:** {passed}",
        f"- **Failed:** {failed}",
        "",
        "| case_id | verdict | details |",
        "| --- | --- | --- |",
    ]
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
    args = parser.parse_args()

    passed, failed = evaluate_file(args.requests, args.output, args.report)
    print(f"Evaluation complete: {passed} PASS, {failed} FAIL. Report: {args.report}")


if __name__ == "__main__":
    main()
