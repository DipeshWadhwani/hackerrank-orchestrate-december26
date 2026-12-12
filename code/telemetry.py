"""Token usage and cost telemetry reporting for evaluation/usage_report.md."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from code.config import MODEL_PRICING_PER_1M


@dataclass
class ModelStats:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0


@dataclass
class RunTelemetry:
    """Accumulates per-model and total calls, tokens, and estimated USD cost."""

    primary_model: str
    per_model: dict[str, ModelStats] = field(default_factory=lambda: defaultdict(ModelStats))
    request_count: int = 0

    def add_case_usage(self, model_name: str, usage_sink: dict[str, int]) -> None:
        self.request_count += 1
        st = self.per_model[model_name]
        st.requests += 1
        st.calls += usage_sink.get("calls", 0)
        st.input_tokens += usage_sink.get("input_tokens", 0)
        st.output_tokens += usage_sink.get("output_tokens", 0)

    def _model_cost(self, model_name: str, st: ModelStats) -> float:
        pricing = MODEL_PRICING_PER_1M.get(model_name, {"input": 0.0, "output": 0.0})
        in_cost = (st.input_tokens / 1_000_000) * pricing["input"]
        out_cost = (st.output_tokens / 1_000_000) * pricing["output"]
        return in_cost + out_cost

    def write_markdown(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        total_calls = sum(s.calls for s in self.per_model.values())
        total_in = sum(s.input_tokens for s in self.per_model.values())
        total_out = sum(s.output_tokens for s in self.per_model.values())
        total_tokens = total_in + total_out
        total_cost = sum(self._model_cost(m, s) for m, s in self.per_model.items())

        avg_tokens = (total_tokens / self.request_count) if self.request_count else 0.0
        avg_cost = (total_cost / self.request_count) if self.request_count else 0.0

        lines = [
            "# Token Usage and Cost Report",
            "",
            f"- **Provider:** Google Gemini / Gemma (via Google ADK + `google-genai`)",
            f"- **Requests Processed:** {self.request_count}",
            f"- **Total Model Calls:** {total_calls}",
            f"- **Input Tokens:** {total_in}",
            f"- **Output Tokens:** {total_out}",
            f"- **Total Tokens:** {total_tokens}",
            f"- **Average Tokens / Request:** {avg_tokens:.2f}",
            f"- **Estimated Total Cost (USD):** ${total_cost:.6f}",
            f"- **Estimated Cost / Request (USD):** ${avg_cost:.6f}",
            "",
            "## Per-Model Breakdown",
            "",
            "| Model | Requests | Calls | Input Tokens | Output Tokens | Total Tokens | Est. Cost (USD) |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for m, st in sorted(self.per_model.items()):
            tot = st.input_tokens + st.output_tokens
            cost = self._model_cost(m, st)
            lines.append(
                f"| `{m}` | {st.requests} | {st.calls} | {st.input_tokens} | {st.output_tokens} | {tot} | ${cost:.6f} |"
            )

        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
