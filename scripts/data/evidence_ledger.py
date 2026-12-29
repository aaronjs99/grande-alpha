from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from grande_alpha.research.evidence_contract import EVIDENCE_POLICY_VERSION


def audit_evidence_ledger(database_path: Path) -> dict[str, Any]:
    """Return a query-only ledger inventory without running migrations or reserving a holdout."""

    result: dict[str, Any] = {
        "database": str(database_path),
        "exists": database_path.is_file(),
        "read_only": True,
        "policy_version": EVIDENCE_POLICY_VERSION,
        "trials": 0,
        "trial_datasets": 0,
        "promotions": 0,
        "promotion_statuses": {},
        "promotion_policy_versions": {},
        "holdouts": 0,
        "holdout_statuses": {},
        "latest_promotion": None,
    }
    if not database_path.is_file():
        return result
    connection = sqlite3.connect(f"{database_path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("PRAGMA query_only=ON")
        tables = {
            row["name"]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "research_trials" in tables:
            row = connection.execute(
                "SELECT COUNT(*) AS n,COUNT(DISTINCT dataset_hash) AS datasets FROM research_trials"
            ).fetchone()
            result["trials"] = int(row["n"])
            result["trial_datasets"] = int(row["datasets"])
        if "research_promotions" in tables:
            result["promotions"] = int(
                connection.execute("SELECT COUNT(*) AS n FROM research_promotions").fetchone()["n"]
            )
            result["promotion_statuses"] = {
                row["status"]: int(row["n"])
                for row in connection.execute(
                    "SELECT status,COUNT(*) AS n FROM research_promotions GROUP BY status"
                )
            }
            result["promotion_policy_versions"] = {
                str(row["policy_version"]): int(row["n"])
                for row in connection.execute(
                    "SELECT policy_version,COUNT(*) AS n FROM research_promotions GROUP BY policy_version"
                )
            }
            latest = connection.execute(
                """SELECT id,created_at,dataset_hash,policy_version,status,source,replay_end,holdout_id
                FROM research_promotions ORDER BY id DESC LIMIT 1"""
            ).fetchone()
            result["latest_promotion"] = dict(latest) if latest is not None else None
        if "research_holdouts" in tables:
            result["holdouts"] = int(
                connection.execute("SELECT COUNT(*) AS n FROM research_holdouts").fetchone()["n"]
            )
            result["holdout_statuses"] = {
                row["status"]: int(row["n"])
                for row in connection.execute(
                    "SELECT status,COUNT(*) AS n FROM research_holdouts GROUP BY status"
                )
            }
        return result
    finally:
        connection.close()
