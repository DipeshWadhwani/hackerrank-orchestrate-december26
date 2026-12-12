"""Configuration and environment settings for the Marketing Decision Agent."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

# Repository root is one level above code/
REPO_ROOT: Path = Path(__file__).resolve().parent.parent
DATASET_DIR: Path = REPO_ROOT / "dataset"
CAMPAIGN_BRIEFS_DIR: Path = DATASET_DIR / "campaign_briefs"
MEDIA_DIR: Path = DATASET_DIR / "media"
OUTPUT_CSV_PATH: Path = REPO_ROOT / "output.csv"
EVALUATION_DIR: Path = REPO_ROOT / "code" / "evaluation"
CACHE_DIR: Path = REPO_ROOT / "code" / ".cache"

# SQLite database paths
DB_PATHS: dict[str, Path] = {
    "ab_tests": DATASET_DIR / "ab_tests.sqlite",
    "ad_limits": DATASET_DIR / "ad_limits.sqlite",
    "ads": DATASET_DIR / "ads.sqlite",
    "case_scopes": DATASET_DIR / "case_scopes.sqlite",
    "delivery_report": DATASET_DIR / "delivery_report.sqlite",
    "outcome_reports": DATASET_DIR / "outcome_reports.sqlite",
    "secondary_reports": DATASET_DIR / "secondary_reports.sqlite",
    "video_segment_metrics": DATASET_DIR / "video_segment_metrics.sqlite",
}

DEFAULT_MODEL: str = "gemini-2.5-flash"

# Placeholder per-1M token USD pricing; update to match the exact model used in the final run.
MODEL_PRICING_PER_1M: dict[str, dict[str, float]] = {
    "gemini-2.5-flash": {"input": 0.15, "output": 0.60},
    "gemini-2.5-pro": {"input": 1.25, "output": 10.00},
}

# Load .env from repo root if present (never commit .env)
load_dotenv(REPO_ROOT / ".env")


def get_google_api_key(*, required: bool = False) -> str | None:
    """Return GOOGLE_API_KEY from environment, ignoring unfilled placeholders."""
    key = os.environ.get("GOOGLE_API_KEY", "").strip()
    if not key or key == "YOUR_GOOGLE_API_KEY_HERE":
        if required:
            raise RuntimeError(
                "GOOGLE_API_KEY is not set. Set it in your environment or .env file "
                "(see .env.example) before running the Gemini agent."
            )
        return None
    return key


def get_model_name() -> str:
    """Return the configured Gemini model identifier."""
    return os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
