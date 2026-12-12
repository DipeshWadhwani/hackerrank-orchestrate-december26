# Marketing Decision Agent — Project README

## 1. Project Overview

Build an AI-powered Marketing Decision Agent for the HackerRank Orchestrate December 2026 hackathon.

The agent must analyse marketing requests, retrieve relevant campaign and advertising data, evaluate performance, and recommend evidence-based budget allocations and marketing improvements.

The system must process all 500 scored requests and generate the required `output.csv`.

## 2. Technology Stack

| Component | Technology |
|---|---|
| Development environment | Antigravity |
| Programming language | Python |
| Agent framework | Google Agent Development Kit (ADK) with agents-CLI|
| LLM / Reasoning Engine | Google Gemini via API key |
| Tools | Tools to process SQLite and CSV data operations in python|
| Data storage | SQLite and CSV |
| Data processing | Pandas and NumPy |
| Media processing | Python image/video processing libraries and Gemini vision capabilities where appropriate |
| Output | CSV and JSON |

**Important:** Use Gemini through the API key stored securely in an environment variable (`GOOGLE_API_KEY`). Never hardcode API credentials.

Do not use Hugging Face or LiteLLM for the LLM connection.

## 3. System Architecture

The system follows this architecture. The model interprets evidence and proposes a plan; deterministic Python code owns data eligibility, metric calculations, allocation limits, serialization and final validation.

## 1. Input Layer

**Purpose:** Understand each marketing request and prepare its requirements before retrieving performance evidence or making decisions.

### Responsibilities

1. Read each row from `marketing_requests.csv`.
2. Identify the relevant client and campaign, then retrieve the corresponding campaign brief.
3. Extract the request-specific `as_of` cutoff date.
4. Identify and structure the client's decision requirements:
   - Primary objective and metric to optimize.
   - Qualifying outcome definition.
   - Secondary metric and its specified limit.
   - Available or remaining budget.
   - Decision deadline, if provided.
   - A/B testing prices, fees, and other test costs, if provided.
5. Identify missing, ambiguous, or conflicting information and preserve it for validation rather than making assumptions.

### Important Rules

- Information may come from both `marketing_requests.csv` and the corresponding campaign brief.
- Do not assume every request contains all the required information.
- Never invent missing budgets, deadlines, test prices, qualifying outcomes, or metric limits.
- Preserve the original `as_of` cutoff for all subsequent evidence retrieval and analysis.
- Do not make ad-selection, budget-allocation, or performance decisions in this layer. Those responsibilities belong to later layers.

### Expected Output

The Input Layer should produce a structured request object containing the extracted information.

Illustrative example:

```python
{
    "case_id": "case_001",
    "campaign_id": "campaign_06",
    "as_of": "2026-12-10",
    "primary_objective": "minimize_cost_per_purchase",
    "qualifying_outcome": "confirmed_purchase",
    "secondary_metric": "return_rate",
    "secondary_limit": 0.08,
    "budget_usd": 10000,
    "deadline": None,
    "test_costs": None
}
```

The actual field names, values, and data types must be determined from the dataset schemas and request definitions.

**Design principle:** The Input Layer establishes what the client wants and the constraints governing the decision. It does not determine which ads deserve funding.

2. **Data Retrieval Layer:** Use narrow, typed, case-scoped Python tools to retrieve only the relevant brief, eligible client scopes, ads, delivery records, outcome and secondary reports, limits, completed tests and creative assets. Return source IDs and provenance with the evidence. Do not expose unrestricted SQL or the full dataset to the model.

3. **Analysis Layer:** Calculate the brief-defined primary and secondary metrics deterministically from the matching delivery/report records. Check comparability before pooling records or interpreting tests. Inspect creative assets only when a specific detail could change the decision.

4. **Pre-Agent Validation:** Validate join coverage, eligibility, effective limits, report definitions, dates, settlement status, denominators and missing data. Make pending, partial-window and unavailable evidence explicit rather than converting it into a confirmed result.

5. **AI Agent Layer:** Use Google ADK with Gemini to interpret the validated evidence, call registered tools as needed, rank supported options and return a structured plan with rationale, evidence references, creative guidance and completed or proposed comparisons. Do not ask the model to write CSV text or invent numeric results.

6. **Allocation and Post-Agent Validation:** Apply an explicit deterministic allocation policy to the ranked plan. Independently validate the proposed amounts, budget, eligibility, scope/ad caps, guardrails, evidence references and every output field. Reject invalid plans and surface the validation errors; do not silently repair them or return success-shaped fallbacks.

7. **Output Layer:** Serialize validated structured records with Python into the exact `output.csv` header and row coverage. Save per-case evaluation verdicts, scored agent traces and full-run usage/cost reporting in the required submission locations.

## 4. Dataset Overview

All supplied datasets are located in `dataset/`.

| Dataset | Purpose |
|---|---|
| `marketing_requests.csv` | 500 scored marketing requests |
| `campaign_briefs/` | Client campaign information and objectives |
| `ads.sqlite` | Ad catalog, copy, CTA and media references |
| `delivery_report.sqlite` | Ad delivery and performance data |
| `outcome_reports.sqlite` | Marketing funnel and outcome data |
| `secondary_reports.sqlite` | Secondary metrics and guardrail measurements |
| `case_scopes.sqlite` | Eligible markets, audiences and placements |
| `ad_limits.sqlite` | Ad-specific spending and fulfillment limits |
| `ab_tests.sqlite` | Completed A/B test comparisons |
| `video_segment_metrics.sqlite` | Timestamped video engagement metrics |
| `media/` | Local creative images and videos |

The relevant relationships are:

- Match a request to `case_scopes` by `case_id`; retrieve its deliveries by `scope_id`.
- Join `delivery_report` to `ads` by `ad_id`. Use the catalog's campaign/source information to distinguish client campaign ads from peer ads.
- Preserve the source `ad_id` in evidence and use that value as `ad_variant_id` in the published output contract.
- Join outcome, secondary and video-segment reports to their delivery using `delivery_id`.
- Join completed comparison assignments to deliveries using `ab_tests.delivery_id`, retaining comparison and arm IDs, assignment method, changed element, held-fixed details and report date.
- Join ad limits using the applicable `scope_id` and `ad_id`. Keep the limit record IDs and effective/report dates.

Inspect the actual database schemas, constraints and report definitions before implementing retrieval logic. The joins above describe the supplied schema; they do not replace validation of keys, missing rows or metric definitions.

For historical evidence, enforce `as_of` in the retrieval layer, not only in the prompt. Include only reports/comparison findings available by the cutoff. A result is confirmed only when its measurement has settled by the cutoff; later-settling or incomplete results remain pending/partial, and missing or unusable evidence is unavailable. Never use post-cutoff information to justify the current allocation.

For each placement, derive eligibility and the effective ceiling deterministically. Exclude ineligible scopes. Apply the request budget, applicable scope spend cap, and relevant ad-specific spend or fulfillment limits; respect limit effective/report dates and semantics. Attach the supporting IDs and independently check each proposed allocation against the resulting ceiling.

## 5. Agent and Tool Integration

The ADK agent must have access only to controlled Python functions registered as tools. Prefer case-scoped functions that return typed, bounded results with source IDs over tools that let the model compose arbitrary database queries.

Potential tool responsibilities include:

- Marketing request retrieval
- Campaign and ad retrieval
- Historical performance retrieval
- Metric calculations
- A/B test analysis
- Creative inspection
- Evidence retrieval
- Budget allocation support

The agent may decide which relevant tools to call based on the request and available evidence, but retrieval tools must enforce the case scope and `as_of` cutoff. Keep data access read-only.

Use Python for deterministic calculations and validation. Use Gemini for interpreting evidence, reasoning and making recommendations.

Do not give the LLM unrestricted access to the datasets.

### Metric and evidence rules

- Use the client's specified primary metric and qualifying-outcome definition. Calculate it from the correct outcome stage and matching delivery records; engagement metrics such as clicks are not substitutes for qualifying outcomes.
- Calculate rates from their underlying counts and denominators. When records are poolable, combine numerators and denominators before calculating the rate; do not average percentages blindly.
- Pool evidence only when the measurement definitions/windows and relevant delivery conditions are compatible. Preserve delivery-level provenance even when reporting a combined result.
- Keep evidence separated by eligible scope, audience, placement, language/device and other relevant delivery dimensions when those differences affect the decision. Use peer results as benchmarks only when the goal, audience and measurement window are comparable.
- Report the primary and secondary metric status for each ad/scope that affects the recommendation. Use the documented statuses (`confirmed`, `pending`, `unavailable`, `partial_window`, or `projected`) accurately; a missing denominator is not zero.
- Make claims about an individual creative element only when the comparison isolates that element. If several elements vary, describe the result as a comparison of the full treatments.
- For completed A/B tests, verify both arms and their assigned deliveries, describe what varied and what was held fixed, and report both primary and secondary outcomes plus pending status. Do not infer causation from a label alone.
- For proposed tests, state the arms, the single intended change where possible, what remains fixed and the result that would change the plan. If the request gives prices, include both arms and one-time fees; compare test cost with budget remaining after rollout. Include delivery/reporting time when the request gives a decision deadline. Proposed test cost does not reduce `unallocated_budget_usd`.

### Creative inspection rules

- Inspect only assets relevant to a decision or a comparison, using the supplied local media references and bounded image/video tools.
- Ground a creative recommendation in what viewers actually saw and in qualifying-outcome evidence. Cite the exact copy, image detail or original-video timestamp/window when relevant.
- Use segment engagement to choose what to test, not as proof that an edit improves the qualifying outcome.
- For a request asking for a new creative, provide a usable scene/visual, copy/headline and CTA as applicable, and cite the evidence that motivated the brief.

## 6. Core Decision Principles

The agent must:

- Optimize the client's specified primary metric, rather than a universal proxy.
- Respect eligible markets/audiences/placements, the request budget, applicable scope caps and ad-specific limits.
- Exclude confirmed secondary-guardrail failures. A pending or unavailable guardrail is not a pass; any allocation despite unresolved risk must be explicitly justified, bounded and accompanied by its uncertainty and a review trigger. **This is the recommended default policy and remains to be confirmed.**
- Rank options using evidence and have deterministic Python code convert that ranking into allocations under the applicable ceilings. **The exact allocation heuristic (for example, conservative rollout size or marginal-return policy) remains to be specified and tested; do not allow arbitrary model-generated amounts to bypass it.**
- Leave unsupported or unsafe budget unallocated. Calculate `unallocated_budget_usd` from rollout allocations only.
- Respect `as_of`; do not present pending, partial-window, projected or unavailable results as confirmed.
- Use completed A/B comparisons when relevant, and bound claims to what their designs support.
- Propose a future test only when it can answer a decision-relevant question; account for test cost and timing where requested.
- Inspect relevant creative assets and cite evidence for every material recommendation.
- Never invent performance results, source IDs, creative details or evidence.

## 7. Output Requirements

Generate `output.csv` in the repository root.

It must contain exactly these eight columns:

1. `case_id`
2. `allocations_json`
3. `unallocated_budget_usd`
4. `decision_metrics_json`
5. `creative_recommendations_json`
6. `comparisons_json`
7. `evidence_refs_json`
8. `rationale`

Follow `dataset/output_json.md` for the exact JSON structures and field requirements.

The final output must have exactly the published eight-column header and exactly one row for every scored `case_id`, with no duplicates or omissions. Each `_json` cell must parse as an array of objects (`[]` when empty); preserve required types and null/status semantics. Validate required fields and types, allow only documented optional fields shown in the JSON guide/worked samples, and reject unknown keys.

The model returns structured per-case plan data. Python performs final serialization and validates:

- Full case coverage, unique IDs, exact header/order and valid CSV quoting.
- Valid JSON arrays and their schemas, including allocation objects and evidence references.
- Allocation totals, nonnegative amounts, budget arithmetic, eligibility and applicable per-scope/ad ceilings.
- The reported decision-metric status and secondary limit check against the available evidence.
- That every cited evidence ID exists in the retrieved case evidence and was available by `as_of`.
- That completed/proposed comparisons and creative claims have the required supporting details.

Do not silently drop a case or emit a plausible-looking fallback when validation fails. Record the failure, correct the underlying retrieval/analysis/agent logic, and rerun.

`evaluation/evaluation.md` inside `code.zip` must contain one evaluator verdict per scored case. `evaluation/usage_report.md` must report the final full-dataset run: providers/models, model-call counts, input/output tokens, total and per-request token averages, and estimated total/per-request cost, with per-model breakdowns when applicable. Include the scored agent traces as required by the challenge.

## 8. Development Instructions

Follow this development sequence:

1. Inspect all datasets, database schemas and relationships.
2. Finalize the technical blueprint, including a deterministic allocation policy and pending-guardrail behavior.
3. Establish the Python project structure and typed data/output models.
4. Build and test case-scoped retrieval tools, explicit joins, `as_of` filtering and evidence provenance.
5. Build and test deterministic metric calculations, comparability checks and missing/pending-data handling.
6. Implement pre-agent validation for joins, scopes, effective limits, dates, report definitions and denominators.
7. Build and test completed-test analysis and targeted creative inspection/recommendation support.
8. Configure and test Gemini API connectivity without exposing credentials.
9. Build the ADK agent, register only controlled tools, and require structured responses.
10. Implement the explicit allocation policy and independent budget/eligibility/guardrail validator.
11. Implement strict output schema validation and deterministic CSV serialization.
12. Develop evaluator checks from the sample requests and worked plans; test structural and constraint failures as well as evidence/reasoning/decision quality.
13. Run the complete evaluator and produce exactly one verdict per scored case.
14. Run all 500 scored requests, produce `output.csv`, and verify exact coverage, schema and constraint invariants.
15. Capture token/cost telemetry from that final full run, export the scored traces, and prepare the required `code.zip` evaluation artifacts.

## 9. Important Coding Rules

- Read `AGENTS.md`, `problem_statement.md`, `README.md` and `SUBMISSION.md` before implementation.
- Follow the official challenge requirements.
- Keep the supplied `dataset/` contents intact.
- Do not hardcode campaign IDs, test labels, expected answers or request-specific recommendations.
- Write modular, reusable and maintainable Python code.
- Test functions/components at their boundaries, including malformed/missing reports, post-cutoff/pending records, incompatible pools, failed limits and zero denominators.
- Do not generate large amounts of unexplained code.
- Explain implementation decisions and important logic.
- Make retries/corrections observable; do not catch broad exceptions or silently substitute defaults.
- Verify output against both the strict schema and independent evaluator checks.
- Keep API keys and other secrets out of source code and submission files.
- Maintain the required append-only `log.txt`; keep logs, staged traces and generated submission files out of version control.

## 10. Working Approach

Develop incrementally and preserve reproducibility for the final 500-case run.

For every component:

1. Understand its purpose.
2. Inspect the relevant data.
3. Implement the component.
4. Explain the code and logic.
5. Test the behavior against representative sample cases and edge conditions.
6. Fix errors and verify results.
7. Integrate it with the remaining system.

Do not begin implementing the entire project in one step. Prioritize correctness, evidence-based decisions, reliability and explainability over unnecessary complexity. Use sample requests and worked plans as test fixtures, but do not hardcode their answers. Run the full evaluator after targeted tests pass and verify that the usage report corresponds to the exact run that produced the submitted `output.csv`.

**Project objective:** Build a functional, evidence-driven marketing decision agent that can reliably analyse 500 requests and produce valid, constraint-compliant recommendations.