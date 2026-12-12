"""Input Layer: parse marketing_requests CSV and load matching campaign briefs."""

from __future__ import annotations

import csv
import re
from functools import lru_cache
from pathlib import Path

from code.config import CAMPAIGN_BRIEFS_DIR
from code.models import MarketingRequest


_CAMPAIGN_ID_RE = re.compile(r"\*\*Campaign ID\*\*\s*`([^`]+)`")


def _opt_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = val.strip()
    return float(s) if s else None


def _opt_str(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    return s if s else None


def load_requests(csv_path: Path) -> list[MarketingRequest]:
    """Load and validate marketing requests from a CSV file."""
    requests: list[MarketingRequest] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            requests.append(
                MarketingRequest(
                    case_id=row["case_id"].strip(),
                    campaign_id=row["campaign_id"].strip(),
                    question=row["question"].strip(),
                    as_of=row["as_of"].strip(),
                    decision_deadline=_opt_str(row.get("decision_deadline")),
                    budget_usd=float(row["budget_usd"]),
                    objective=row["objective"].strip(),  # type: ignore[arg-type]
                    success_event=row["success_event"].strip(),
                    outcome_value_usd=_opt_float(row.get("outcome_value_usd")),
                    incentive_cost_usd=_opt_float(row.get("incentive_cost_usd")),
                    secondary_metric=row["secondary_metric"].strip(),
                    secondary_operator=row["secondary_operator"].strip(),  # type: ignore[arg-type]
                    secondary_limit_pct=float(row["secondary_limit_pct"]),
                )
            )
    return requests


@lru_cache(maxsize=1)
def _index_campaign_briefs() -> dict[str, tuple[Path, str]]:
    """Index all campaign brief markdown files by Campaign ID."""
    index: dict[str, tuple[Path, str]] = {}
    for md_path in sorted(CAMPAIGN_BRIEFS_DIR.glob("*.md")):
        text = md_path.read_text(encoding="utf-8")
        m = _CAMPAIGN_ID_RE.search(text)
        if m:
            index[m.group(1).strip()] = (md_path, text)
    return index


def get_campaign_brief(campaign_id: str) -> dict[str, str]:
    """Return brief file path and markdown text for a campaign_id."""
    index = _index_campaign_briefs()
    if campaign_id not in index:
        raise KeyError(f"No campaign brief found for campaign_id={campaign_id!r}")
    path, text = index[campaign_id]
    return {"brief_path": str(path), "campaign_id": campaign_id, "content": text}
