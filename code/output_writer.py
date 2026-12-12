"""Deterministic CSV serializer for output.csv."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from code.models import OutputRow


CSV_HEADER: list[str] = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _compact_json(items: list[Any]) -> str:
    payload = [item.model_dump() for item in items]
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def write_output_csv(rows: list[OutputRow], output_path: Path) -> None:
    """Serialize OutputRow objects to CSV with UTF-8, LF line endings, and exact header."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(CSV_HEADER)
        for r in rows:
            writer.writerow(
                [
                    r.case_id,
                    _compact_json(r.allocations),
                    r.unallocated_budget_usd,
                    _compact_json(r.decision_metrics),
                    _compact_json(r.creative_recommendations),
                    _compact_json(r.comparisons),
                    _compact_json(r.evidence_refs),
                    r.rationale,
                ]
            )
