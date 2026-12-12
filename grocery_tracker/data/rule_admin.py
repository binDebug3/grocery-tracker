"""List and edit explicit and learned item rules."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from grocery_tracker.data.schema import DEFAULT_TRACKER
from grocery_tracker.receipts.receipt_parser import parse_lines


def list_learned_rules(
    connection: sqlite3.Connection, tracker_id: str
) -> dict[str, list[dict[str, str]]]:
    """Return the tracker’s remembered names and categories for the Rules page.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker whose corrections are requested.

    Returns
    -------
    dict[str, list[dict[str, str]]]
        Names and categories mapped to their saved matching rules.
    """
    return {
        field: [
            dict(row)
            for row in connection.execute(
                f"SELECT merchant, item_key, {field} AS value FROM {table} "
                "WHERE tracker_id = ? ORDER BY merchant, item_key",
                (tracker_id,),
            )
        ]
        for field, table in (("name", "item_names"), ("category", "item_categories"))
    }


def list_rules(
    connection: sqlite3.Connection, tracker_id: str = DEFAULT_TRACKER
) -> list[dict[str, Any]]:
    """List reusable item rules.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    list[dict[str, Any]]
        Rule records.
    """
    return [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM rules WHERE tracker_id = ? ORDER BY merchant, match_text",
            (tracker_id,),
        )
    ]


def list_rule_suggestions(
    connection: sqlite3.Connection, tracker_id: str = DEFAULT_TRACKER
) -> dict[str, list[str]]:
    """Collect prior store and item labels for rule form autocomplete.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    dict[str, list[str]]
        Distinct saved and OCR-derived labels for each rule field.
    """
    labels: dict[str, set[str]] = {
        "merchant": set(),
        "match_text": set(),
        "name": set(),
    }
    for row in connection.execute(
        "SELECT merchant FROM receipts WHERE merchant != '' AND tracker_id = ?",
        (tracker_id,),
    ):
        labels["merchant"].add(str(row["merchant"]))
    for row in connection.execute(
        "SELECT i.raw_name, i.name FROM items i JOIN receipts r "
        "ON r.id = i.receipt_id WHERE r.tracker_id = ? AND i.kind = 'purchase'",
        (tracker_id,),
    ):
        labels["match_text"].add(str(row["raw_name"]))
        labels["name"].add(str(row["name"]))
    for rule in list_rules(connection, tracker_id):
        for field, values in labels.items():
            if rule[field]:
                values.add(str(rule[field]))
    for row in connection.execute(
        "SELECT o.lines_json FROM ocr_results o JOIN receipts r "
        "ON r.id = o.receipt_id WHERE o.status = 'completed' AND r.tracker_id = ? "
        "ORDER BY o.extracted_at DESC LIMIT 100",
        (tracker_id,),
    ):
        parsed = parse_lines(json.loads(row["lines_json"]))
        if parsed["merchant"]:
            labels["merchant"].add(parsed["merchant"])
        for item in parsed["items"]:
            labels["match_text"].add(item["raw_name"])
    return {
        field: sorted(values, key=str.casefold)[:300]
        for field, values in labels.items()
    }


def change_rule(
    connection: sqlite3.Connection, tracker_id: str, payload: dict[str, Any]
) -> bool:
    """Update or delete one explicit or remembered rule in its owning tracker.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current rule update transaction.
    tracker_id : str
        Tracker containing the rule.
    payload : dict[str, Any]
        Rule identity, action, and replacement fields for an edit.

    Returns
    -------
    bool
        Whether the rule existed.
    """
    kind = payload.get("kind")
    action = payload.get("action")
    if action not in ("update", "delete"):
        raise ValueError("Select a rule action")
    if kind == "explicit":
        explicit_key = (tracker_id, str(payload.get("id", "")))
        if action == "delete":
            cursor = connection.execute(
                "DELETE FROM rules WHERE tracker_id = ? AND id = ?", explicit_key
            )
        else:
            cursor = connection.execute(
                "UPDATE rules SET merchant = ?, match_text = ?, name = ?, category = ? "
                "WHERE tracker_id = ? AND id = ?",
                (*rule_fields(payload), *explicit_key),
            )
        return cursor.rowcount == 1
    if kind not in ("name", "category"):
        raise ValueError("Select a rule type")
    table = "item_names" if kind == "name" else "item_categories"
    key = (
        tracker_id,
        str(payload.get("merchant", "")),
        str(payload.get("item_key", "")),
    )
    where = "WHERE tracker_id = ? AND merchant = ? AND item_key = ?"
    if action == "delete":
        cursor = connection.execute(f"DELETE FROM {table} {where}", key)
    else:
        value = str(payload.get("value", "")).strip()
        if not value or len(value) > (200 if kind == "name" else 80):
            raise ValueError("Enter a valid replacement value")
        cursor = connection.execute(
            f"UPDATE {table} SET {kind} = ? {where}", (value, *key)
        )
    return cursor.rowcount == 1


def rule_fields(payload: dict[str, Any]) -> tuple[str, ...]:
    """Read the editable fields shared by explicit rule creation and updates.

    Parameters
    ----------
    payload : dict[str, Any]
        Merchant, match text, name, and category inputs.

    Returns
    -------
    tuple[str, ...]
        Cleaned text fields in persistence order.
    """
    fields = tuple(
        str(payload.get(key, "")).strip()
        for key in ("merchant", "match_text", "name", "category")
    )
    if not all(fields[1:]):
        raise ValueError("Match text, name, and category are required")
    return fields


def create_rule(
    connection: sqlite3.Connection,
    payload: dict[str, Any],
    tracker_id: str = DEFAULT_TRACKER,
) -> str:
    """Create an explicit user-approved match rule.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    payload : dict[str, Any]
        Merchant, match text, product name, and category.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    str
        New rule identifier.
    """
    fields = rule_fields(payload)
    rule_id = str(uuid.uuid4())
    connection.execute(
        "INSERT INTO rules (id, merchant, match_text, name, category, tracker_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (rule_id, *fields, tracker_id),
    )
    connection.commit()
    return rule_id
