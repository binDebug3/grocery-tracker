"""Find duplicate receipts and record their resolution."""

from __future__ import annotations

import sqlite3
from datetime import date
from typing import Any


def duplicate_receipts(
    connection: sqlite3.Connection, receipt: dict[str, Any]
) -> list[dict[str, Any]]:
    """Find active receipts in the same tracker with matching purchase details.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt : dict[str, Any]
        Current receipt, with parsed details if available.

    Returns
    -------
    list[dict[str, Any]]
        Other receipts with matching store, purchase date, and total.
    """
    if receipt["deleted_at"] or receipt["status"] not in {"confirmed", "needs_review"}:
        return []
    details = receipt if receipt["status"] == "confirmed" else receipt["suggestions"]
    if not details or not details.get("merchant") or details.get("total_cents") is None:
        return []
    purchased_at = details.get("purchased_at") or ""
    try:
        if date.fromisoformat(purchased_at).isoformat() != purchased_at:
            return []
    except ValueError:
        return []
    merchant = "".join(
        char for char in details["merchant"].casefold() if char.isalnum()
    )
    if not merchant:
        return []
    matches = connection.execute(
        """
        WITH candidates AS (
            SELECT r.id, r.receipt_image, r.uploaded_at,
                CASE WHEN r.status = 'confirmed' THEN r.merchant
                    ELSE json_extract(p.initial_parse_json, '$.merchant')
                    END AS merchant,
                CASE WHEN r.status = 'confirmed' THEN r.purchased_at
                    ELSE json_extract(p.initial_parse_json, '$.purchased_at')
                    END AS purchased_at,
                CASE WHEN r.status = 'confirmed' THEN r.total_cents
                    ELSE json_extract(p.initial_parse_json, '$.total_cents')
                    END AS total_cents
            FROM receipts r
            LEFT JOIN receipt_parse_comparisons p ON p.receipt_id = r.id
            WHERE r.tracker_id = ? AND r.id != ? AND r.deleted_at IS NULL
                AND r.status IN ('confirmed', 'needs_review')
                AND NOT EXISTS (
                    SELECT 1 FROM receipt_duplicate_dismissals d
                    WHERE d.left_receipt_id = min(r.id, ?)
                        AND d.right_receipt_id = max(r.id, ?)
                )
        )
        SELECT id, receipt_image, merchant, purchased_at, total_cents
        FROM candidates WHERE purchased_at = ? AND total_cents = ?
        ORDER BY uploaded_at DESC, id
        """,
        (
            receipt["tracker_id"],
            receipt["id"],
            receipt["id"],
            receipt["id"],
            purchased_at,
            details["total_cents"],
        ),
    )
    return [
        dict(row)
        for row in matches
        if "".join(
            char for char in (row["merchant"] or "").casefold() if char.isalnum()
        )
        == merchant
    ]


def keep_duplicate_receipts(
    connection: sqlite3.Connection, tracker_id: str, first: str, second: str
) -> bool:
    """Persist a keep-both decision for two active receipts in one tracker.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current decision transaction.
    tracker_id : str
        Tracker authorized by the caller.
    first : str
        Receipt being reviewed.
    second : str
        Receipt compared with it.

    Returns
    -------
    bool
        Whether both distinct receipts are active in the tracker.
    """
    if first == second:
        return False
    left, right = sorted((first, second))
    matched = connection.execute(
        "SELECT COUNT(*) FROM receipts WHERE tracker_id = ? AND deleted_at IS NULL "
        "AND id IN (?, ?)",
        (tracker_id, left, right),
    ).fetchone()[0]
    if matched != 2:
        return False
    connection.execute(
        "INSERT OR IGNORE INTO receipt_duplicate_dismissals VALUES (?, ?)",
        (left, right),
    )
    return True
