"""Token usage and cost telemetry reporting for evaluation/usage_report.md."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from code.config import MODEL_PRICING_PER_1M


@dataclass
class RunTelemetry:
    """Accumulates model calls, tokens, and estimated USD cost for a run."""

    model_name: str
    request_count: int = 0
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    failures: list[str] = field(default_factory=list)

    def add_case_usage(self, usage_sink: dict[str, int]) -> None:
        self.request_count += 1
        self.calls += usage_sink.get("calls", 0)
        self.input_tokens += usage_sink.get("input_tokens", 0)
        self.output_tokens += usage_sink.get("output_tokens", 0)

    def estimate_cost_usd(self) -> float:
        pricing = MODEL_PRICING_PER_1M.get(self.model_name, {"input": 0.0, "output": 0.0})
        in_cost = (self.input_tokens / 1_000_000) * pricing["input"]
        out_cost = (self.output_tokens / 1_000_000) * pricing["output"]
        return round(in_cost + out_cost, 6)

    def write_markdown(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        total_tokens = self.input_tokens + self.output_tokens
        avg_tokens = (total_tokens / self.request_count) if self.request_count else 0.0
        total_cost = self.estimate_cost_usd()
        avg_cost = (total_cost / self.request_count) if self.request_count else 0.0

        md = (
            "# Token Usage and Cost Report\n\n"
            f"- **Provider:** Google Gemini (via Google ADK + `google-genai`)\n"
            f"- **Model:** `{self.model_name}`\n"
            f"- **Requests Processed:** {self.request_count}\n"
            f"- **Total Model Calls:** {self.calls}\n"
            f"- **Input Tokens:** {self.input_tokens}\n"
            f"- **Output Tokens:** {self.output_tokens}\n"
            f"- **Total Tokens:** {total_tokens}\n"
            f"- **Average Tokens / Request:** {avg_tokens:.2f}\n"
            f"- **Estimated Total Cost (USD):** ${total_cost:.6f}\n"
            f"- **Estimated Cost / Request (USD):** ${avg_cost:.6f}\n"
        )
        path.write_text(md, encoding="utf-8")
