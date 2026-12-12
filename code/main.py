"""CLI entry point for running the Marketing Decision Agent pipeline."""

from __future__ import annotations

import argparse
from pathlib import Path

from code.agent import run_case_agent
from code.allocation_and_validation import allocate_from_proposal, validate_output_row
from code.config import DATASET_DIR, EVALUATION_DIR, OUTPUT_CSV_PATH, get_model_name
from code.input_layer import load_requests
from code.models import OutputRow
from code.output_writer import write_output_csv
from code.pre_validation import build_case_evidence_bundle
from code.telemetry import RunTelemetry


MAX_RETRIES = 2


def process_case(request, telemetry: RunTelemetry) -> OutputRow:
    """Run pre-validation, ADK agent, deterministic allocation, and post-validation for one case."""
    bundle = build_case_evidence_bundle(request)
    feedback: str | None = None
    last_errors: list[str] = []

    for attempt in range(1, MAX_RETRIES + 2):
        usage_sink: dict[str, int] = {}
        proposal, used_model = run_case_agent(
            bundle, validation_feedback=feedback, usage_sink=usage_sink
        )
        telemetry.add_case_usage(used_model, usage_sink)

        row = allocate_from_proposal(bundle, proposal)
        errors = validate_output_row(row, bundle)
        if not errors:
            return row

        last_errors = errors
        feedback = "\n".join(f"- {e}" for e in errors)
        print(f"[{request.case_id}] Attempt {attempt} failed validation: {errors}")

    raise RuntimeError(
        f"Case {request.case_id} failed post-agent validation after {MAX_RETRIES + 1} attempts: {last_errors}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Marketing Decision Agent pipeline.")
    parser.add_argument(
        "--input",
        type=Path,
        default=DATASET_DIR / "marketing_requests.csv",
        help="Input marketing_requests CSV path.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_CSV_PATH,
        help="Output CSV path.",
    )
    parser.add_argument("--limit", type=int, default=None, help="Process only the first N requests.")
    parser.add_argument("--case-id", type=str, default=None, help="Process a single case_id.")
    parser.add_argument(
        "--usage-report",
        type=Path,
        default=EVALUATION_DIR / "usage_report.md",
        help="Path to write usage_report.md.",
    )
    args = parser.parse_args()

    requests = load_requests(args.input)
    if args.case_id:
        requests = [r for r in requests if r.case_id == args.case_id]
    if args.limit is not None:
        requests = requests[: args.limit]

    telemetry = RunTelemetry(primary_model=get_model_name())
    rows: list[OutputRow] = []
    for req in requests:
        rows.append(process_case(req, telemetry))

    write_output_csv(rows, args.output)
    telemetry.write_markdown(args.usage_report)
    print(f"Wrote {len(rows)} rows to {args.output} and usage report to {args.usage_report}.")


if __name__ == "__main__":
    main()
