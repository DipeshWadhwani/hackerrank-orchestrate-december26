"""Data Retrieval Layer: read-only, case-scoped, as_of-enforced SQLite queries."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from code.config import DB_PATHS


def _connect_ro(db_key: str) -> sqlite3.Connection:
    """Open a read-only SQLite connection with Row factory."""
    db_path: Path = DB_PATHS[db_key]
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


def _placeholders(items: list[str]) -> str:
    return ",".join("?" for _ in items)


def get_case_scopes(case_id: str) -> list[dict[str, Any]]:
    """Retrieve all scopes (eligible and ineligible) for a given case_id."""
    with _connect_ro("case_scopes") as conn:
        rows = conn.execute(
            "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id,),
        ).fetchall()
    return _rows_to_dicts(rows)


def get_deliveries_for_scopes(scope_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve deliveries for scope_ids with delivery_date <= as_of."""
    if not scope_ids:
        return []
    ph = _placeholders(scope_ids)
    with _connect_ro("delivery_report") as conn:
        rows = conn.execute(
            f"SELECT * FROM delivery_report WHERE scope_id IN ({ph}) AND delivery_date <= ? ORDER BY delivery_id",
            [*scope_ids, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_ads_by_ids(ad_ids: list[str]) -> list[dict[str, Any]]:
    """Retrieve ad catalog entries for specific ad_ids."""
    if not ad_ids:
        return []
    ph = _placeholders(ad_ids)
    with _connect_ro("ads") as conn:
        rows = conn.execute(
            f"SELECT * FROM ads WHERE ad_id IN ({ph}) ORDER BY ad_id",
            ad_ids,
        ).fetchall()
    return _rows_to_dicts(rows)


def get_campaign_ads(campaign_id: str) -> list[dict[str, Any]]:
    """Retrieve all ads (campaign and peer) linked to campaign_id."""
    with _connect_ro("ads") as conn:
        rows = conn.execute(
            "SELECT * FROM ads WHERE campaign_id = ? ORDER BY ad_id",
            (campaign_id,),
        ).fetchall()
    return _rows_to_dicts(rows)


def get_outcome_reports(delivery_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve outcome reports for delivery_ids available by as_of."""
    if not delivery_ids:
        return []
    ph = _placeholders(delivery_ids)
    with _connect_ro("outcome_reports") as conn:
        rows = conn.execute(
            f"SELECT * FROM outcome_reports WHERE delivery_id IN ({ph}) AND reported_on <= ? ORDER BY report_id",
            [*delivery_ids, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_secondary_reports(delivery_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve secondary metric reports for delivery_ids available by as_of."""
    if not delivery_ids:
        return []
    ph = _placeholders(delivery_ids)
    with _connect_ro("secondary_reports") as conn:
        rows = conn.execute(
            f"SELECT * FROM secondary_reports WHERE delivery_id IN ({ph}) AND reported_on <= ? ORDER BY report_id",
            [*delivery_ids, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_ad_limits(scope_ids: list[str], ad_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve ad-specific spend/capacity limits effective and reported by as_of."""
    if not scope_ids or not ad_ids:
        return []
    ph_s = _placeholders(scope_ids)
    ph_a = _placeholders(ad_ids)
    with _connect_ro("ad_limits") as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM ad_limits
            WHERE scope_id IN ({ph_s})
              AND ad_id IN ({ph_a})
              AND reported_on <= ?
              AND effective_on <= ?
            ORDER BY effective_on DESC, reported_on DESC, limit_id DESC
            """,
            [*scope_ids, *ad_ids, as_of, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_ab_tests(delivery_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve completed A/B test rows for delivery_ids reported by as_of."""
    if not delivery_ids:
        return []
    ph = _placeholders(delivery_ids)
    with _connect_ro("ab_tests") as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM ab_tests
            WHERE comparison_id IN (
                SELECT DISTINCT comparison_id FROM ab_tests
                WHERE delivery_id IN ({ph}) AND reported_on <= ?
            )
            AND reported_on <= ?
            ORDER BY comparison_id, arm_id, delivery_id
            """,
            [*delivery_ids, as_of, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_video_segments(delivery_ids: list[str], as_of: str) -> list[dict[str, Any]]:
    """Retrieve video segment engagement metrics for delivery_ids reported by as_of."""
    if not delivery_ids:
        return []
    ph = _placeholders(delivery_ids)
    with _connect_ro("video_segment_metrics") as conn:
        rows = conn.execute(
            f"""
            SELECT * FROM video_segment_metrics
            WHERE delivery_id IN ({ph}) AND reported_on <= ?
            ORDER BY delivery_id, segment_start_ms
            """,
            [*delivery_ids, as_of],
        ).fetchall()
    return _rows_to_dicts(rows)


def get_peer_scopes_and_deliveries(campaign_id: str, as_of: str) -> dict[str, Any]:
    """Retrieve peer ads for campaign_id along with their peer scopes and deliveries <= as_of."""
    all_ads = get_campaign_ads(campaign_id)
    peer_ads = [a for a in all_ads if a["ad_source"] == "peer"]
    if not peer_ads:
        return {"peer_ads": [], "peer_scopes": [], "peer_deliveries": []}

    peer_ad_ids = [a["ad_id"] for a in peer_ads]
    ph_a = _placeholders(peer_ad_ids)
    with _connect_ro("delivery_report") as conn:
        peer_deliveries = _rows_to_dicts(
            conn.execute(
                f"SELECT * FROM delivery_report WHERE ad_id IN ({ph_a}) AND delivery_date <= ? ORDER BY delivery_id",
                [*peer_ad_ids, as_of],
            ).fetchall()
        )
    peer_scope_ids = sorted({d["scope_id"] for d in peer_deliveries})
    peer_scopes: list[dict[str, Any]] = []
    if peer_scope_ids:
        ph_s = _placeholders(peer_scope_ids)
        with _connect_ro("case_scopes") as conn:
            peer_scopes = _rows_to_dicts(
                conn.execute(
                    f"SELECT * FROM case_scopes WHERE scope_id IN ({ph_s}) AND case_id IS NULL ORDER BY scope_id",
                    peer_scope_ids,
                ).fetchall()
            )
    return {
        "peer_ads": peer_ads,
        "peer_scopes": peer_scopes,
        "peer_deliveries": peer_deliveries,
    }
