# Marketing Decision Agent — Implementation Plan

## Goal Description

Build an evidence-driven **Marketing Decision Agent** in `code/` for the HackerRank Orchestrate December 2026 challenge. The system will process all **500** scored requests in `dataset/marketing_requests.csv`, retrieve and validate case-scoped historical evidence from the 8 SQLite databases, 30 campaign briefs, and 88 media assets under `dataset/`, use **Google ADK** (`google-adk 2.13.0`) with **Google Gemini** (`google-genai 2.34.0` via `GOOGLE_API_KEY`) to interpret evidence and rank/recommend actions, and apply deterministic Python logic for metric calculation, budget allocation, strict schema/constraint validation, and CSV serialization.

The final deliverables are:
- `output.csv` at the repository root (8 exact columns, 500 rows, UTF-8 LF, compact single-line JSON).
- `code/evaluation/evaluation.md` (one evaluator verdict per scored `case_id`).
- `code/evaluation/usage_report.md` (model calls, input/output tokens, averages, and estimated costs for the final 500-case run).
- Clean submission archives (`code.zip` and `chat_transcript.zip`) per [SUBMISSION.md](file:///f:/HackerRank%20Hackathon/hackerrank-orchestrate-december26/SUBMISSION.md).

---

## User Review Required

> [!IMPORTANT]
> **Pending / Unavailable Secondary Guardrail Policy:**
> `project_sol_arch.md` notes that the policy for `pending` or `unavailable` secondary guardrails is a recommended default and remains to be confirmed:
> - **Proposed Default:** Exclude any `(ad_id, scope_id)` with a `confirmed` secondary-guardrail failure (`meets_limit == false`). Treat `pending` or `unavailable` secondary metrics as *not* a pass (`meets_limit == null`): either hold back budget from unconfirmed options when a confirmed passing option exists, or allow a strictly bounded/capped allocation only when explicitly justified with uncertainty and a review trigger.
> - Please confirm if you want strict exclusion of unconfirmed guardrails or bounded allocation with justification.

> [!IMPORTANT]
> **Deterministic Allocation Policy:**
> The model ranks eligible, evidence-supported options rather than inventing dollar amounts. Python converts the ranking into `allocations_json`:
> - **Proposed Default:** Sort eligible, guardrail-compliant `(ad_id, scope_id)` pairs by the request's primary objective (`cost_per_outcome` ascending, `max_confirmed_outcomes` descending, `net_value` descending), and greedily allocate up to each placement's effective ceiling (`min(remaining_budget, scope.max_spend_usd, ad_limit.max_spend_usd)`), leaving unsupported or unsafe budget in `unallocated_budget_usd`.
> - Please confirm if you prefer greedy allocation up to effective ceilings or a conservative split/cap heuristic.

> [!WARNING]
> **API Key & Model Selection:**
> - Ensure `GOOGLE_API_KEY` is set in your environment or `.env` file (excluded from git and `code.zip`).
> - **Proposed Model Strategy:** Use `gemini-2.5-flash` as the primary reasoning model for the 500-case batch (fast, cost-effective, strong structured output) and cache multimodal media inspections per unique `media_path` (only 60 `.jpg` and 28 `.mp4` files exist across all 30 campaigns) so media tokens are spent at most once per asset.

---

## Codebase & Dataset Findings

From inspecting `dataset/` and the project docs:
1. **Scored & Sample Requests:**
   - `dataset/marketing_requests.csv`: 500 rows with columns `case_id, campaign_id, question, as_of, decision_deadline, budget_usd, objective, success_event, outcome_value_usd, incentive_cost_usd, secondary_metric, secondary_operator, secondary_limit_pct`.
   - Distinct `objective` values: `cost_per_outcome`, `net_value`, `max_confirmed_outcomes`.
   - Distinct `secondary_operator` values: `<=`, `>=`.
   - `dataset/sample_marketing_requests.csv` + `dataset/sample_output.csv`: 37 worked sample cases for testing and evaluator calibration.
2. **SQLite Databases (8 files, all read-only):**
   - `case_scopes.sqlite` (`case_scopes`, 1239 rows): `scope_id`, `case_id` (`NULL` for peer scopes), `country`, `region`, `audience`, `platform`, `channel`, `device`, `os`, `language`, `age_band`, `eligible` (`0`/`1`), `max_spend_usd`.
   - `ads.sqlite` (`ads`, 221 rows): `ad_id`, `campaign_id`, `ad_copy`, `cta`, `media_path`, `ad_source` (`campaign` | `peer`), `brand`.
   - `delivery_report.sqlite` (`delivery_report`, 2155 rows): `delivery_id`, `scope_id`, `delivery_date`, `impressions`, `clicks`, `interactions`, `video_starts`, `spend_usd`, `ad_id`.
   - `outcome_reports.sqlite` (`outcome_reports`, 4571 rows): `report_id`, `delivery_id`, `event`, `stage` (`funnel` | `outcome`), `count`, `reported_on`, `settles_on`, `measurement_definition`.
   - `secondary_reports.sqlite` (`secondary_reports`, 2193 rows): `report_id`, `delivery_id`, `metric`, `numerator`, `denominator`, `window_days`, `reported_on`, `settles_on`.
   - `ad_limits.sqlite` (`ad_limits`, 792 rows): `limit_id`, `scope_id`, `ad_id`, `max_spend_usd`, `remaining_capacity`, `effective_on`, `reported_on`, `reason`.
   - `ab_tests.sqlite` (`ab_tests`, 210 rows): `comparison_id`, `arm_id`, `delivery_id`, `assignment_method`, `changed_element`, `held_fixed`, `reported_on`.
   - `video_segment_metrics.sqlite` (`video_segment_metrics`, 594 rows): `segment_report_id`, `delivery_id`, `segment_start_ms`, `segment_end_ms`, `playbacks_at_start`, `playbacks_at_end`, `cta_clicks`, `reported_on`.
3. **Media & Briefs:**
   - `dataset/campaign_briefs/`: 30 markdown briefs.
   - `dataset/media/`: 60 `.jpg` images and 28 `.mp4` videos.

---

## Architecture Overview

```mermaid
flowchart LR
    A[Input Layer<br/>marketing_requests.csv + briefs] --> B[Data Retrieval Layer<br/>Case-scoped SQLite + as_of filter]
    B --> C[Analysis Layer<br/>Deterministic metrics + A/B pairing]
    C --> D[Pre-Agent Validation<br/>Joins, eligibility, caps, statuses]
    D --> E[AI Agent Layer<br/>Google ADK + Gemini + Media Cache]
    E --> F[Allocation & Post-Validation<br/>Deterministic budget + schema checks]
    F --> G[Output Layer<br/>output.csv + evaluation.md + usage_report.md]
```

---

## Proposed Changes

All implementation code will live under `code/` with no modifications to `dataset/`.

### 1. Core Models & Configuration

#### [NEW] `code/config.py`
- Centralize paths (`DATASET_DIR`, `OUTPUT_CSV_PATH`, `EVALUATION_DIR`), `GOOGLE_API_KEY` loading via `python-dotenv` / `os.environ`, model identifiers, and Gemini token pricing constants for cost reporting.
- Fail fast if `GOOGLE_API_KEY` is missing when running the agent.

#### [NEW] `code/models.py`
- Define strict Pydantic v2 models matching `dataset/output_json.md`:
  - `ScopeRef(scope_id: str)`
  - `AllocationItem(ad_variant_id: str, scope: ScopeRef, allocation_usd: float | int)`
  - `PrimaryMetric(name: str, value: float | int | None, unit: str, status: Literal["confirmed", "pending", "unavailable", "partial_window", "projected"])`
  - `SecondaryMetric(name: str, value: float | int | None, unit: str, status: ..., operator: Literal["<=", ">="], limit: float | int, meets_limit: bool | None)`
  - `DecisionMetricItem`, `CreativeRecommendationItem`, `ComparisonItem`, `EvidenceRefItem`
  - `AgentPlanProposal`: Structured output schema returned by the ADK agent (ranked options, creative recommendations, comparisons, evidence refs, rationale) — intentionally excluding arbitrary dollar amounts so Python owns final allocation math.
  - `OutputRow`: Exact 8-column contract with `extra="forbid"` to reject unknown keys.

---

### 2. Input, Retrieval & Deterministic Analysis Layers

#### [NEW] `code/input_layer.py`
- Parse each row of `marketing_requests.csv` into a typed `MarketingRequest`.
- Match `campaign_id` to its corresponding `dataset/campaign_briefs/*.md` file and extract brief metadata (goal, qualifying outcome, budget, testing allowance, decision deadline) without inventing missing fields.
- Extract request-specific constraints from `question` (e.g., per-ad signed contribution terms, test arm prices/one-time fees, delivery/reporting lead times) as structured optional metadata.

#### [NEW] `code/retrieval.py`
- Read-only SQLite helper (`sqlite3.connect(f"file:{path}?mode=ro", uri=True)`).
- Case-scoped, `as_of`-enforced query functions:
  - `get_case_scopes(case_id)`
  - `get_deliveries_for_scopes(scope_ids, as_of)` (`delivery_date <= as_of`)
  - `get_ads(ad_ids, campaign_id)`
  - `get_outcome_reports(delivery_ids, as_of)` (`reported_on <= as_of`)
  - `get_secondary_reports(delivery_ids, as_of)` (`reported_on <= as_of`)
  - `get_ad_limits(scope_ids, ad_ids, as_of)` (`reported_on <= as_of` and `effective_on <= as_of`)
  - `get_ab_tests(delivery_ids, as_of)` (`reported_on <= as_of`)
  - `get_video_segments(delivery_ids, as_of)` (`reported_on <= as_of`)
  - `get_peer_benchmarks(campaign_id, as_of)` (for `ad_source == 'peer'` and `case_scopes.case_id IS NULL`)
- Every returned record preserves its exact source ID (`report_id`, `limit_id`, `comparison_id`, `segment_report_id`, `delivery_id`) for provenance.

#### [NEW] `code/analysis.py`
- **Primary metric calculation** from matching `outcome_reports` (`event == request.success_event` or brief-aligned stage) and `delivery_report.spend_usd`:
  - `cost_per_outcome`: `total_spend / confirmed_outcomes` (status `unavailable` if denominator is 0 or outcomes missing).
  - `max_confirmed_outcomes`: `confirmed_outcomes`.
  - `net_value`: `(confirmed_outcomes * outcome_value) - total_spend - (outcomes * incentive_cost)` (or signed contribution per unit if specified in the request).
- **Secondary metric calculation** from `secondary_reports`:
  - Pool `sum(numerator) / sum(denominator) * 100` only when `metric`, `window_days`, and settlement status are compatible.
  - Determine `status`: `pending` if `settles_on > as_of` or `numerator is None`; `unavailable` if `denominator == 0` or no report exists; `confirmed` if settled by `as_of`.
  - Compute `meets_limit` (`True`/`False`/`None`).
- **Effective ceiling calculation** per `(ad_id, scope_id)`:
  - `0` if `scope.eligible == 0`.
  - Otherwise `min(budget_usd, scope.max_spend_usd, ad_limit.max_spend_usd, capacity_cap)` using the latest applicable `ad_limits` record as of `as_of`.
- **A/B test analysis**:
  - Group `ab_tests` by `comparison_id` and `arm_id`, verify both arms exist, compute primary & secondary metrics per arm, and summarize `changed_element` vs `held_fixed`.

#### [NEW] `code/pre_validation.py`
- Validate join coverage, missing reports, zero denominators, `pending`/`partial_window` flags, and scope eligibility before invoking the LLM.
- Produce a clean `CaseEvidenceBundle` containing all deterministic metrics, ceilings, completed test summaries, and available `source_id`s.

---

### 3. Multimodal Media Inspection & ADK Agent Layer

#### [NEW] `code/media_inspector.py`
- Bounded, cached media inspection using `google.genai`:
  - For `.jpg` images: inspect visual scene, text overlay, product framing, and CTA.
  - For `.mp4` videos: upload/inspect via Gemini multimodal API aligned with `video_segment_metrics` timestamps (`segment_start_ms`–`segment_end_ms`) to identify opening hook, product demo timing, and CTA.
  - Cache descriptions on disk (`code/.cache/media_cache.json`, excluded from `code.zip` or kept clean) keyed by `media_path` so each of the 88 assets is analyzed once.

#### [NEW] `code/agent.py`
- Define the Google ADK `Agent` using `google.adk.agents.Agent` with `gemini-2.5-flash` (via `GOOGLE_API_KEY`).
- Register narrow, read-only, case-scoped Python tools:
  - `get_case_brief_and_constraints`
  - `get_validated_performance_summary`
  - `get_completed_ab_tests`
  - `get_video_segment_dropoffs`
  - `inspect_creative_asset`
  - `get_peer_benchmark_ads`
- Instruct the agent to return a structured `AgentPlanProposal` JSON matching our Pydantic schema, citing only `source_id`s present in `CaseEvidenceBundle`.

---

### 4. Allocation, Post-Validation, Telemetry & Output

#### [NEW] `code/allocation_and_validation.py`
- **Deterministic Allocator:** Takes the agent's ranked `(ad_variant_id, scope_id)` preferences and allocates `budget_usd` greedily (or per confirmed policy) up to each placement's deterministic effective ceiling, computing `unallocated_budget_usd = budget_usd - sum(allocations)`.
- **Independent Post-Agent Validator:**
  - Verifies every `source_id` in `evidence_refs_json` exists in the case's `as_of`-filtered evidence.
  - Verifies `allocations_json` respects `eligible == 1`, scope caps, ad limits, and `sum(allocation_usd) + unallocated_budget_usd == budget_usd`.
  - Verifies `decision_metrics_json` matches Python-computed values and statuses (`null` vs `0`).
  - Verifies `comparisons_json` and `creative_recommendations_json` schemas (and test cost/deadline fields when prices/deadlines are provided).
  - Surfaces validation errors explicitly (triggers observable retry with feedback, never silently repairs or emits fake fallbacks).

#### [NEW] `code/telemetry.py`
- Tracks per-case and aggregate model calls, input tokens, output tokens, and estimated USD cost.
- Writes `code/evaluation/usage_report.md` from the exact run that produces `output.csv`.

#### [NEW] `code/output_writer.py`
- Serializes validated `OutputRow` records into `output.csv` at the repository root using UTF-8, LF line endings, exact 8-column header, and compact single-line JSON (`separators=(",", ":")`).

#### [MODIFY] `code/main.py`
- CLI entry point:
  - `--input` (default `dataset/marketing_requests.csv`, or `dataset/sample_marketing_requests.csv`)
  - `--output` (default `output.csv`)
  - `--limit` / `--case-id` for incremental testing
  - `--workers` for bounded concurrent execution with rate-limit handling.

---

### 5. Evaluator & Submission Artifacts

#### [MODIFY] `code/evaluation/main.py`
- Independent evaluator checking all three dimensions from `problem_statement.md`:
  1. **Evidence:** Cutoff (`as_of`) compliance, scope/campaign matching, valid `source_id` provenance.
  2. **Reasoning:** Metric accuracy against deterministic Python calculations, valid A/B isolation claims, test cost/timing math when applicable, grounded creative references.
  3. **Decision:** Objective alignment, eligibility, budget & ceiling compliance, secondary guardrail compliance.
- Outputs one verdict per scored `case_id` (`PASS` / `FAIL` with reason) to `code/evaluation/evaluation.md`.

#### [NEW] `code/tests/`
- Unit tests (`pytest` / `unittest`) for boundary cases: `as_of` cutoff filtering, `settles_on` pending status, zero denominators, incompatible pooling, `eligible == 0`, `ad_limits` effective dates, `net_value` calculation, and schema rejection.

#### [NEW] `code/README.md` & `code/requirements.txt`
- Setup instructions, single command to reproduce `output.csv`, explanation of comparison handling, evaluator logic, and nondeterminism/cost notes as required by `SUBMISSION.md`.

---

## Verification Plan

### Automated Tests
1. **Unit & Boundary Tests:**
   ```powershell
   python -m pytest code/tests
   ```
   Verify all edge cases (post-cutoff records, pending settlements, zero denominators, ineligible scopes, ad limits, schema validation).
2. **Sample Benchmark Run (37 cases):**
   ```powershell
   python code/main.py --input dataset/sample_marketing_requests.csv --output code/sample_run_output.csv
   python code/evaluation/main.py --requests dataset/sample_marketing_requests.csv --output code/sample_run_output.csv --report code/evaluation/sample_evaluation.md
   ```
   Compare decisions, metrics, and constraints against `dataset/sample_output.csv`.
3. **Full Scored Run (500 cases):**
   ```powershell
   python code/main.py --input dataset/marketing_requests.csv --output output.csv
   python code/evaluation/main.py --requests dataset/marketing_requests.csv --output output.csv --report code/evaluation/evaluation.md
   ```
4. **Output & Archive Verification:**
   - Verify `output.csv` has 501 lines (header + 500 unique `case_id`s), UTF-8 LF, valid compact JSON in all `_json` columns.
   - Verify `code/evaluation/evaluation.md` has 500 verdicts and `code/evaluation/usage_report.md` matches the final run.
   - Build and verify `code.zip` and `chat_transcript.zip` (`log.txt` + `agent-trace.zip`).
