"""Unit tests for deterministic allocation, post-validation, and CSV serialization."""

from __future__ import annotations

import csv
import tempfile
import unittest
from pathlib import Path

from code.allocation_and_validation import allocate_from_proposal, validate_output_row
from code.config import DATASET_DIR
from code.input_layer import load_requests
from code.models import AgentPlanProposal, EvidenceRefItem, RankedOption
from code.output_writer import CSV_HEADER, write_output_csv
from code.pre_validation import build_case_evidence_bundle


class TestAllocationAndWriter(unittest.TestCase):
    def test_case_01_deterministic_allocation_and_csv(self) -> None:
        reqs = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        bundle = build_case_evidence_bundle(reqs[0])

        proposal = AgentPlanProposal(
            ranked_options=[
                RankedOption(ad_variant_id="ad_13", scope_id="scope_29"),
                RankedOption(ad_variant_id="ad_13", scope_id="scope_110"),  # fails secondary
                RankedOption(ad_variant_id="ad_12", scope_id="scope_110"),
            ],
            evidence_refs=[
                EvidenceRefItem(source_id="ad-limit_01", detail="Boston ad_12 capped at $55.")
            ],
            rationale="Fund ad_13 in Seattle ($110) and ad_12 in Boston ($55); leave $15 unallocated.",
        )

        row = allocate_from_proposal(bundle, proposal)
        errors = validate_output_row(row, bundle)
        self.assertEqual(errors, [])

        allocs = {(a.ad_variant_id, a.scope.scope_id): a.allocation_usd for a in row.allocations}
        self.assertEqual(allocs, {("ad_13", "scope_29"): 110, ("ad_12", "scope_110"): 55})
        self.assertEqual(row.unallocated_budget_usd, 15)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "out.csv"
            write_output_csv([row], out_path)
            raw = out_path.read_bytes()
            self.assertNotIn(b"\r\n", raw)  # LF line endings
            with out_path.open("r", encoding="utf-8", newline="") as f:
                parsed = list(csv.reader(f))
            self.assertEqual(parsed[0], CSV_HEADER)
            self.assertEqual(len(parsed), 2)
            self.assertEqual(parsed[1][0], "case_01")

    def test_validator_rejects_ungrounded_source_id(self) -> None:
        reqs = load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        bundle = build_case_evidence_bundle(reqs[0])

        proposal = AgentPlanProposal(
            ranked_options=[RankedOption(ad_variant_id="ad_13", scope_id="scope_29")],
            evidence_refs=[
                EvidenceRefItem(source_id="fake-report_999", detail="Hallucinated ID.")
            ],
            rationale="Test.",
        )
        row = allocate_from_proposal(bundle, proposal)
        errors = validate_output_row(row, bundle)
        self.assertTrue(any("fake-report_999" in e for e in errors))


if __name__ == "__main__":
    unittest.main()
