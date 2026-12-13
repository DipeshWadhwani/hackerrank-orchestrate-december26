# Marketing Decision Agent — Solution & Evaluation Guide

## Overview

This directory contains the runnable Marketing Decision Agent built with **Google ADK** (`google-adk`) and **Google Gemini / Gemma** (`google-genai`), plus deterministic Python retrieval, metric calculation, budget allocation, validation, and evaluation.

## Setup

1. Install Python 3.11+ dependencies from the repository root:
   ```bash
   python -m pip install -r code/requirements.txt
   ```
2. Configure your API key in the environment or an untracked `.env` at the repository root:
   ```env
   GOOGLE_API_KEY=your_actual_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   GEMINI_FALLBACK_MODEL=gemma-4-31b-it
   ```

## Reproduce `output.csv`

Run the full 500-case pipeline from the repository root:

```powershell
python -m code.main --input dataset/marketing_requests.csv --output output.csv
```

This generates:
- `output.csv` at the repository root (UTF-8, LF, exact 8-column header).
- `code/evaluation/usage_report.md` with per-model and total call, token, and cost telemetry.

For subset/sample runs:

```powershell
python -m code.main --input dataset/sample_marketing_requests.csv --limit 10 --output code/test_sample_10.csv --usage-report code/evaluation/sample_10_usage_report.md
```

## Evaluation Pipeline

The independent evaluator (`code/evaluation/main.py`) verifies every scored `case_id` across three dimensions:

1. **Evidence:** Every `source_id` in `evidence_refs_json` and every `comparison_id` in analyzed `comparisons_json` must exist in the case's `as_of`-filtered `CaseEvidenceBundle`.
2. **Reasoning:** Every `decision_metrics_json` entry must match the deterministic Python primary/secondary metric statuses (`confirmed`, `pending`, `unavailable`).
3. **Decision:** `allocations_json` + `unallocated_budget_usd` must equal `budget_usd`, respect `eligible == 1`, scope caps, ad-specific limits, and exclude confirmed secondary-guardrail failures (`meets_limit == false`).

### Running the Evaluator

- **Full 500-case evaluation:**
  ```powershell
  python -m code.evaluation.main --requests dataset/marketing_requests.csv --output output.csv --report code/evaluation/evaluation.md
  ```
- **10-case baseline evaluation case (`code/test_sample_10.csv`):**
  ```powershell
  python -m code.evaluation.main --requests dataset/sample_marketing_requests.csv --output code/test_sample_10.csv --reference dataset/sample_output.csv --partial --report code/evaluation/sample_10_evaluation.md
  ```
- **Automated unit & evaluation regression tests:**
  ```powershell
  python -m unittest discover -s code/tests -v
  ```

### How Comparison Results & Nondeterminism Are Handled

- **A/B Comparisons:** `code/analysis.py` joins `ab_tests.sqlite` to `delivery_report.sqlite`, `outcome_reports.sqlite`, and `secondary_reports.sqlite` as of `as_of`, computing per-arm primary and secondary metrics deterministically before the LLM interprets them.
- **Nondeterminism & Cost Control:** The LLM only ranks eligible options and writes grounded rationale/comparisons/creative guidance; Python owns all metric math, USD allocations, and strict Pydantic validation (with up to 2 observable retries on validation failure). Sliding-window rate limiting (`15 RPM / 250K TPM / 500 RPD` for `gemini-3.5-flash-lite` and `30 RPM / 16K TPM / 14.4K RPD` fallback to `gemma-4-31b-it`) keeps runs within quota.
