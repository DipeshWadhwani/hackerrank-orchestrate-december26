"""CLI entry point with concurrent batching and JSONL checkpoint/resume support."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from code.agent import run_case_agent_async
from code.allocation_and_validation import allocate_from_proposal, validate_output_row
from code.config import CACHE_DIR, DATASET_DIR, EVALUATION_DIR, OUTPUT_CSV_PATH, get_model_name
from code.input_layer import load_requests
from code.models import MarketingRequest, OutputRow
from code.output_writer import write_output_csv
from code.pre_validation import build_case_evidence_bundle
from code.telemetry import RunTelemetry


MAX_RETRIES = 2


async def process_case_async(
    request: MarketingRequest,
) -> tuple[OutputRow, list[tuple[str, dict[str, int]]]]:
    """Run pre-validation, ADK agent, deterministic allocation, and post-validation for one case."""
    bundle = build_case_evidence_bundle(request)
    feedback: str | None = None
    last_errors: list[str] = []
    usage_events: list[tuple[str, dict[str, int]]] = []

    for attempt in range(1, MAX_RETRIES + 2):
        usage_sink: dict[str, int] = {}
        proposal, used_model = await run_case_agent_async(
            bundle, validation_feedback=feedback, usage_sink=usage_sink
        )
        usage_events.append((used_model, usage_sink))

        row = allocate_from_proposal(bundle, proposal)
        errors = validate_output_row(row, bundle)
        if not errors:
            return row, usage_events

        last_errors = errors
        feedback = "\n".join(f"- {e}" for e in errors)
        print(f"[{request.case_id}] Attempt {attempt} failed validation: {errors}", flush=True)

    raise RuntimeError(
        f"Case {request.case_id} failed post-agent validation after {MAX_RETRIES + 1} attempts: {last_errors}"
    )


def _load_checkpoint(ckpt_path: Path) -> dict[str, tuple[OutputRow, list[tuple[str, dict[str, int]]]]]:
    completed: dict[str, tuple[OutputRow, list[tuple[str, dict[str, int]]]]] = {}
    if not ckpt_path.exists():
        return completed
    with ckpt_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            row = OutputRow.model_validate(rec["row"])
            events = [(e["model"], e["usage"]) for e in rec["events"]]
            completed[row.case_id] = (row, events)
    return completed


def _append_checkpoint(
    ckpt_path: Path, row: OutputRow, events: list[tuple[str, dict[str, int]]]
) -> None:
    ckpt_path.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "row": row.model_dump(),
        "events": [{"model": m, "usage": u} for m, u in events],
    }
    with ckpt_path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")


async def run_batch_async(
    requests: list[MarketingRequest],
    *,
    workers: int,
    ckpt_path: Path | None,
    resume: bool,
) -> tuple[list[OutputRow], RunTelemetry]:
    completed = _load_checkpoint(ckpt_path) if (resume and ckpt_path) else {}
    if completed:
        print(f"Resuming from checkpoint: {len(completed)}/{len(requests)} cases already done.", flush=True)

    sem = asyncio.Semaphore(max(1, workers))
    ckpt_lock = asyncio.Lock()
    done_count = len(completed)
    total = len(requests)

    async def _worker(req: MarketingRequest) -> None:
        nonlocal done_count
        if req.case_id in completed:
            return
        async with sem:
            row, events = await process_case_async(req)
        async with ckpt_lock:
            completed[req.case_id] = (row, events)
            if ckpt_path is not None:
                _append_checkpoint(ckpt_path, row, events)
            done_count += 1
            if done_count % 10 == 0 or done_count == total:
                models_used = ",".join(sorted({m for m, _ in events}))
                print(f"Progress: {done_count}/{total} ({req.case_id} via {models_used})", flush=True)

    pending = [r for r in requests if r.case_id not in completed]
    await asyncio.gather(*(_worker(r) for r in pending))

    telemetry = RunTelemetry(primary_model=get_model_name())
    ordered_rows: list[OutputRow] = []
    for req in requests:
        row, events = completed[req.case_id]
        ordered_rows.append(row)
        for model_name, usage_sink in events:
            telemetry.add_case_usage(model_name, usage_sink)
    return ordered_rows, telemetry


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
    parser.add_argument("--workers", type=int, default=4, help="Concurrent async workers.")
    parser.add_argument("--resume", action="store_true", help="Resume from JSONL checkpoint.")
    parser.add_argument(
        "--checkpoint",
        type=Path,
        default=CACHE_DIR / "run_checkpoint.jsonl",
        help="Checkpoint JSONL path.",
    )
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

    ckpt_path = args.checkpoint if (args.resume or len(requests) > 10) else None
    rows, telemetry = asyncio.run(
        run_batch_async(requests, workers=args.workers, ckpt_path=ckpt_path, resume=args.resume)
    )

    write_output_csv(rows, args.output)
    telemetry.write_markdown(args.usage_report)
    print(f"Wrote {len(rows)} rows to {args.output} and usage report to {args.usage_report}.")


if __name__ == "__main__":
    main()
