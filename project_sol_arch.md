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
| Agent framework | Google Agent Development Kit (ADK) |
| LLM / Reasoning Engine | Google Gemini via API key |
| Data storage | SQLite and CSV |
| Data processing | Pandas and NumPy |
| Media processing | Python image/video processing libraries and Gemini vision capabilities where appropriate |
| Output | CSV and JSON |

**Important:** Use Gemini through the API key stored securely in an environment variable (`GOOGLE_API_KEY`). Never hardcode API credentials.

Do not use Hugging Face or LiteLLM for the LLM connection.

## 3. System Architecture

The system follows this architecture:

1. **Input Layer:** Read `marketing_requests.csv` and understand client requirements, primary metrics, secondary constraints, budgets and decision cutoffs.

2. **Data Retrieval Layer:** Retrieve relevant information from SQLite databases, CSV files, campaign briefs and media assets using Python functions.

3. **Analysis Layer:** Calculate marketing metrics, analyse campaign performance, compare ads and evaluate A/B tests using Python.

4. **Pre-Agent Validation:** Validate retrieved data, eligibility, reporting cutoffs, missing values and data quality.

5. **AI Agent Layer:** Use Google ADK with Gemini to interpret requirements, call registered Python tools, reason over retrieved evidence and generate recommendations.

6. **Post-Agent Validation:** Independently verify budget allocations, spending limits, secondary constraints, evidence references and output structure. Allow controlled correction when validation fails.

7. **Output Layer:** Generate the final `output.csv` following the exact submission schema.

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

Inspect the actual database schemas and relationships before implementing retrieval logic. Do not assume column names or data relationships.

## 5. Agent and Tool Integration

The ADK agent must have access to controlled Python functions registered as tools.

Potential tool responsibilities include:

- Marketing request retrieval
- Campaign and ad retrieval
- Historical performance retrieval
- Metric calculations
- A/B test analysis
- Creative inspection
- Evidence retrieval
- Budget allocation support

The agent should decide which tools to call based on the request and available evidence.

Use Python for deterministic calculations and validation. Use Gemini for interpreting evidence, reasoning and making recommendations.

Do not give the LLM unrestricted access to the datasets.

## 6. Core Decision Principles

The agent must:

- Optimize the client's specified primary metric.
- Respect all secondary metric constraints.
- Never exceed available budgets or applicable spending limits.
- Respect the `as_of` cutoff when retrieving historical evidence.
- Consider eligible markets, audiences and placements.
- Use completed A/B comparisons when relevant.
- Propose future experiments when justified.
- Inspect relevant creative assets when they can support a decision.
- Cite supporting evidence for recommendations.
- Leave unsupported budget unallocated.
- Never invent performance results or evidence.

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

The final output must cover all 500 scored requests.

## 8. Development Instructions

Follow this development sequence:

1. Inspect all datasets, database schemas and relationships.
2. Finalize the technical blueprint.
3. Establish the Python project structure.
4. Build and test data retrieval tools.
5. Build and test the metric calculation engine.
6. Implement pre-agent validation.
7. Build and test A/B testing and creative analysis tools.
8. Configure and test Gemini API connectivity.
9. Build the ADK agent and register Python tools.
10. Implement budget allocation and decision logic.
11. Implement post-agent validation.
12. Generate and verify `output.csv`.
13. Run the evaluator across all scored requests.
14. Prepare submission files and required reports.

## 9. Important Coding Rules

- Read `AGENTS.md`, `problem_statement.md`, `README.md` and `SUBMISSION.md` before implementation.
- Follow the official challenge requirements.
- Keep the supplied `dataset/` contents intact.
- Do not hardcode campaign IDs, test labels, expected answers or request-specific recommendations.
- Write modular, reusable and maintainable Python code.
- Test every function and component before integrating it.
- Do not generate large amounts of unexplained code.
- Explain implementation decisions and important logic.
- Verify all outputs against the evaluator and official schema.
- Keep API keys and other secrets out of source code and submission files.
- Maintain the required append-only `log.txt` and submission artifacts.

## 10. Working Approach

Develop incrementally.

For every component:

1. Understand its purpose.
2. Inspect the relevant data.
3. Implement the component.
4. Explain the code and logic.
5. Test every method.
6. Fix errors and verify results.
7. Integrate it with the remaining system.

Do not begin implementing the entire project in one step. Prioritize correctness, evidence-based decisions, reliability and explainability over unnecessary complexity.

**Project objective:** Build a functional, evidence-driven marketing decision agent that can reliably analyse 500 requests and produce valid, constraint-compliant recommendations.