"""Regression tests for the independent evaluation pipeline."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from code.config import DATASET_DIR, REPO_ROOT
from code.evaluation.main import evaluate_file


class TestEvaluationPipeline(unittest.TestCase):
    def test_sample_10_experiment_passes_evaluator(self) -> None:
        report_path = REPO_ROOT / "code" / "evaluation" / "sample_10_evaluation.md"
        passed, failed = evaluate_file(
            DATASET_DIR / "sample_marketing_requests.csv",
            REPO_ROOT / "code" / "test_sample_10.csv",
            report_path,
            reference_path=DATASET_DIR / "sample_output.csv",
            partial=True,
        )
        self.assertEqual(passed, 10)
        self.assertEqual(failed, 0)
        self.assertTrue(report_path.exists())

    def test_official_37_samples_pass_evaluator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            report_path = Path(tmp) / "eval.md"
            passed, failed = evaluate_file(
                DATASET_DIR / "sample_marketing_requests.csv",
                DATASET_DIR / "sample_output.csv",
                report_path,
            )
            self.assertEqual(passed, 37)
            self.assertEqual(failed, 0)

    def test_evaluator_catches_bad_source_id_and_budget_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_csv = Path(tmp) / "bad.csv"
            report_path = Path(tmp) / "bad_eval.md"
            with (REPO_ROOT / "code" / "test_case_01.csv").open("r", encoding="utf-8", newline="") as f:
                rows = list(csv.DictReader(f))
            # Corrupt evidence_refs_json and unallocated_budget_usd
            rows[0]["evidence_refs_json"] = json.dumps(
                [{"source_id": "nonexistent_999", "detail": "Invalid."}]
            )
            rows[0]["unallocated_budget_usd"] = "999"

            with bad_csv.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
                writer.writeheader()
                writer.writerow(rows[0])

            passed, failed = evaluate_file(
                DATASET_DIR / "sample_marketing_requests.csv",
                bad_csv,
                report_path,
                partial=True,
            )
            self.assertEqual(passed, 0)
            self.assertEqual(failed, 1)
            report_text = report_path.read_text(encoding="utf-8")
            self.assertIn("nonexistent_999", report_text)
            self.assertIn("Budget mismatch", report_text)


if __name__ == "__main__":
    unittest.main()
