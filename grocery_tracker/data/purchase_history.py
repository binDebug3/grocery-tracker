"""Query purchases and manage links between item histories."""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from collections.abc import Generator
from typing import Any

from grocery_tracker.data.item_rules import remember_item_category, remember_item_name
from grocery_tracker.data.schema import DEFAULT_TRACKER
from grocery_tracker.receipts.receipt_parser import (
    WEIGHT_UNITS,
)

POUNDS_PER_UNIT = {"lb": 1.0, "oz": 1 / 16, "kg": 1 / 0.45359237, "g": 1 / 453.59237}


def receipt_comparisons(
    connection: sqlite3.Connection,
    tracker_id: str,
    receipt_ids: list[str] | None,
) -> Generator[tuple[dict[str, Any], str]]:
    """Read saved parser feedback for confirmed receipts in one tracker.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.
    receipt_ids : list of str or None
        Specific receipts to include, or None for all confirmed receipts.

    Yields
    ------
    tuple of dict and str
        Comparison data and the original receipt's relative photo path.
    """
    selected = json.dumps(receipt_ids) if receipt_ids is not None else None
    rows = connection.execute(
        """
        SELECT r.*, p.parser_version, p.initial_parse_json, p.final_review_json,
            o.lines_json
        FROM receipts r
        LEFT JOIN receipt_parse_comparisons p ON p.receipt_id = r.id
        LEFT JOIN ocr_results o ON o.rowid = (
            SELECT rowid FROM ocr_results
            WHERE receipt_id = r.id AND status = 'completed'
            ORDER BY rowid LIMIT 1
        )
        WHERE r.tracker_id = ? AND r.status = 'confirmed' AND r.deleted_at IS NULL
            AND (? IS NULL OR r.id IN (SELECT value FROM json_each(?)))
        ORDER BY r.uploaded_at DESC, r.id DESC
        """,
        (tracker_id, selected, selected),
    )
    for row in rows:
        if row["final_review_json"] is None:
            corrected = {
                field: row[field]
                for field in (
                    "merchant",
                    "purchased_at",
                    "street",
                    "city",
                    "state",
                    "zip_code",
                    "tax_cents",
                    "total_cents",
                )
            }
            corrected["items"] = [
                dict(item)
                for item in connection.execute(
                    "SELECT raw_name, item_code, name, category, quantity, unit, "
                    "price_cents, kind FROM items WHERE receipt_id = ? "
                    "ORDER BY position",
                    (row["id"],),
                )
            ]
        else:
            corrected = json.loads(row["final_review_json"])
        lines = json.loads(row["lines_json"]) if row["lines_json"] else None
        yield (
            {
                "receipt_id": row["id"],
                "parser_version": row["parser_version"],
                "original_parse": (
                    json.loads(row["initial_parse_json"])
                    if row["initial_parse_json"] is not None
                    else None
                ),
                "corrected_receipt": corrected,
                "ocr_text": (
                    "\n".join(str(line.get("text", "")) for line in lines)
                    if lines is not None
                    else None
                ),
            },
            row["receipt_image"],
        )


def comparison_amount(quantity: str, unit: str) -> tuple[float | None, str]:
    """Normalize compatible weight observations to pounds.

    Parameters
    ----------
    quantity : str
        Saved item quantity as printed or corrected by the reviewer.
    unit : str
        Saved unit label.

    Returns
    -------
    tuple[float or None, str]
        Positive comparison quantity and unit, or None for an unusable amount.
    """
    unit = unit.strip().lower() or "each"
    weight = WEIGHT_UNITS.get(unit)
    comparison_unit = "lb" if weight else unit
    try:
        amount = float(quantity.strip().replace(",", "."))
    except ValueError:
        return None, comparison_unit
    if weight:
        amount *= POUNDS_PER_UNIT[weight]
    return (amount if math.isfinite(amount) and amount > 0 else None), comparison_unit


def list_insight_purchases(
    connection: sqlite3.Connection,
    tracker_id: str = DEFAULT_TRACKER,
    receipt_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Read confirmed purchases and lines for local analytics views.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    receipt_ids : list of str or None
        Optional confirmed receipt selection.

    Returns
    -------
    list[dict[str, Any]]
        Confirmed purchases with their saved item lines.
    """
    selected = json.dumps(receipt_ids) if receipt_ids is not None else None
    purchases = connection.execute(
        "SELECT id, merchant, purchased_at, street, city, state, zip_code, "
        "total_cents, "
        "COALESCE(MAX(0, total_cents - COALESCE((SELECT SUM(price_cents) "
        "FROM items WHERE receipt_id = receipts.id AND excluded_from_spending = 1"
        "), 0)), 0) AS spending_cents "
        "FROM receipts WHERE status = 'confirmed' AND deleted_at IS NULL "
        "AND tracker_id = ? AND (? IS NULL OR id IN (SELECT value FROM json_each(?))) "
        "ORDER BY purchased_at DESC, id DESC",
        (tracker_id, selected, selected),
    ).fetchall()
    result = []
    for purchase in purchases:
        row = dict(purchase)
        row["items"] = [
            dict(item)
            for item in connection.execute(
                "SELECT id, raw_name, name, category, quantity, unit, "
                "price_cents, item_code, excluded_from_spending "
                "FROM items WHERE receipt_id = ? AND kind = 'purchase' "
                "ORDER BY position",
                (row["id"],),
            )
        ]
        for item in row["items"]:
            saved = connection.execute(
                "SELECT details FROM price_details WHERE item_id = ?", (item["id"],)
            ).fetchone()
            item["price_details"] = json.loads(saved[0]) if saved else {}
            item["comparison_quantity"], item["comparison_unit"] = comparison_amount(
                item["quantity"], item["unit"]
            )
        result.append(row)
    _apply_price_profiles(result)
    return result


def _apply_price_profiles(result: list[dict[str, Any]]) -> None:
    """Fill missing comparison details from compatible saved purchases.

    Parameters
    ----------
    result : list[dict[str, Any]]
        Confirmed receipts with price details and normalized item quantities.
    """
    profiles: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    counties: dict[tuple[str, ...], str] = {}
    for receipt in result:
        branch = tuple(
            str(receipt[key]).strip().lower()
            for key in ("merchant", "street", "city", "state")
        )
        for item in receipt["items"]:
            details = item["price_details"]
            if details.get("county") and receipt["street"]:
                counties[branch] = str(details["county"])
            if details.get("confirmed") and item["item_code"]:
                identity = (
                    str(receipt["merchant"]).strip().lower(),
                    str(item["item_code"]),
                    str(item["raw_name"]),
                    str(item["comparison_unit"]),
                )
                if (
                    details.get("unit") == item["comparison_unit"]
                    and float(details.get("quantity", 0)) == item["comparison_quantity"]
                ):
                    profiles[identity] = details
    for receipt in result:
        branch = tuple(
            str(receipt[key]).strip().lower()
            for key in ("merchant", "street", "city", "state")
        )
        for item in receipt["items"]:
            if item["price_details"]:
                continue
            identity = (
                str(receipt["merchant"]).strip().lower(),
                str(item["item_code"]),
                str(item["raw_name"]),
                str(item["comparison_unit"]),
            )
            profile = profiles.get(identity)
            if profile and item["comparison_quantity"]:
                item["price_details"] = {
                    "variant": profile["variant"],
                    "quantity": str(item["comparison_quantity"]),
                    "unit": item["comparison_unit"],
                    "county": counties.get(branch, ""),
                    "confirmed": True,
                }


def list_purchase_history_links(
    connection: sqlite3.Connection, tracker_id: str
) -> dict[str, list[list[str]]]:
    """Read explicitly linked purchase identities in display order.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.

    Returns
    -------
    dict
        Group identifiers mapped to ordered name and comparison-unit pairs.
    """
    rows = connection.execute(
        "SELECT group_id, name, unit FROM purchase_history_links "
        "WHERE tracker_id = ? ORDER BY group_id, position",
        (tracker_id,),
    )
    groups: dict[str, list[list[str]]] = {}
    for row in rows:
        groups.setdefault(row["group_id"], []).append([row["name"], row["unit"]])
    return groups


def purchase_history_item_ids(
    connection: sqlite3.Connection, tracker_id: str
) -> dict[tuple[str, str], set[str]]:
    """Index confirmed purchase lines by saved name and comparison unit.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.

    Returns
    -------
    dict
        Name-and-unit pairs mapped to the current confirmed item IDs.
    """
    rows = connection.execute(
        "SELECT i.id, i.name, i.quantity, i.unit FROM items i "
        "JOIN receipts r ON r.id = i.receipt_id WHERE r.tracker_id = ? "
        "AND r.status = 'confirmed' AND r.deleted_at IS NULL AND i.kind = 'purchase'",
        (tracker_id,),
    )
    identities: dict[tuple[str, str], set[str]] = {}
    for row in rows:
        _, unit = comparison_amount(row["quantity"], row["unit"])
        identities.setdefault((row["name"].strip().lower(), unit), set()).add(row["id"])
    return identities


def change_purchase_history_links(
    connection: sqlite3.Connection, tracker_id: str, payload: dict[str, Any]
) -> dict[str, list[list[str]]]:
    """Link or unlink purchase identities with an explicit membership preview.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.
    payload : dict
        Action, selected name-and-unit pairs, and confirmed membership preview.

    Returns
    -------
    dict
        Updated group membership for the tracker.
    """
    action = payload.get("action")
    source = payload.get("source")
    target = payload.get("target")
    if (
        action not in ("link", "unlink")
        or not isinstance(source, list)
        or len(source) != 2
        or not all(isinstance(value, str) and value for value in source)
        or not isinstance(target, list)
        or len(target) != 2
        or not all(isinstance(value, str) and value for value in target)
    ):
        raise ValueError("Select valid purchase variants.")
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        groups = list_purchase_history_links(connection, tracker_id)
        source_id = next((key for key, rows in groups.items() if source in rows), None)
        target_id = next((key for key, rows in groups.items() if target in rows), None)
        if action == "unlink":
            if not source_id or target not in groups[source_id]:
                raise ValueError(
                    "The linked variant is unavailable. Reopen Item history."
                )
            members = groups[source_id]
            if payload.get("members") != members:
                raise ValueError("The group has changed. Reopen Item history.")
            replacement = [member for member in members if member != target]
        else:
            if source == target or (source_id is not None and source_id == target_id):
                raise ValueError("Select a variant outside this purchase history.")
            live = purchase_history_item_ids(connection, tracker_id)
            if tuple(source) not in live or tuple(target) not in live:
                raise ValueError(
                    "A selected variant is unavailable. Reopen Item history."
                )
            replacement = groups.get(source_id or "", [source]) + groups.get(
                target_id or "", [target]
            )
            if payload.get("members") != replacement:
                raise ValueError("The group has changed. Reopen Item history.")
        connection.execute(
            "DELETE FROM purchase_history_links WHERE tracker_id = ? "
            "AND group_id IN (?, ?)",
            (tracker_id, source_id, target_id),
        )
        if len(replacement) > 1:
            group_id = source_id or target_id or uuid.uuid4().hex
            connection.executemany(
                "INSERT INTO purchase_history_links "
                "(tracker_id, name, unit, group_id, position) VALUES (?, ?, ?, ?, ?)",
                (
                    (tracker_id, name, unit, group_id, i)
                    for i, (name, unit) in enumerate(replacement)
                ),
            )
        return list_purchase_history_links(connection, tracker_id)


def move_purchase_history_links(
    connection: sqlite3.Connection,
    tracker_id: str,
    ids: set[str],
    value: str,
) -> None:
    """Carry linked membership through a complete Insights rename.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open database in the same transaction as the rename.
    tracker_id : str
        Authorized tracker.
    ids : set of str
        Item IDs selected for renaming.
    value : str
        New saved name.
    """
    groups = list_purchase_history_links(connection, tracker_id)
    if not groups:
        return
    by_identity = purchase_history_item_ids(connection, tracker_id)
    destination = value.lower()
    replacements: dict[str, list[tuple[str, str]]] = {}
    owners: dict[tuple[str, str], str] = {}
    for group_id, members in groups.items():
        updated: list[tuple[str, str]] = []
        for name, unit in members:
            matching = by_identity.get((name, unit), set())
            identity = (destination if matching and matching <= ids else name, unit)
            if owners.setdefault(identity, group_id) != group_id:
                raise ValueError(
                    "Unlink the variant before merging two linked histories."
                )
            if identity not in updated:
                updated.append(identity)
        if updated != [tuple(member) for member in members]:
            replacements[group_id] = updated
    for group_id in replacements:
        connection.execute(
            "DELETE FROM purchase_history_links WHERE tracker_id = ? AND group_id = ?",
            (tracker_id, group_id),
        )
    for group_id, replacement in replacements.items():
        if len(replacement) > 1:
            connection.executemany(
                "INSERT INTO purchase_history_links "
                "(tracker_id, name, unit, group_id, position) VALUES (?, ?, ?, ?, ?)",
                (
                    (tracker_id, name, unit, group_id, i)
                    for i, (name, unit) in enumerate(replacement)
                ),
            )


def update_insight_items(
    connection: sqlite3.Connection, tracker_id: str, payload: dict[str, Any]
) -> None:
    """Update a single field on selected confirmed items atomically.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker containing the purchases.
    payload : dict[str, Any]
        Selected item IDs and a replacement name or category.
    """
    ids = payload.get("item_ids")
    fields = {"name": 200, "category": 80}
    field = payload.get("field")
    value = payload.get("value")
    if (
        not isinstance(ids, list)
        or not ids
        or not all(isinstance(item_id, str) and item_id for item_id in ids)
        or not isinstance(field, str)
        or field not in fields
        or not isinstance(value, str)
        or not 0 < len(value.strip()) <= fields[field]
    ):
        raise ValueError("Select purchase items and enter a valid name or category")
    value = value.strip()
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        if field == "name":
            move_purchase_history_links(connection, tracker_id, set(ids), value)
        for item_id in dict.fromkeys(ids):
            updated = connection.execute(
                f"UPDATE items SET {field} = ? WHERE id = ? AND kind = 'purchase' "
                "AND receipt_id IN (SELECT id FROM receipts WHERE tracker_id = ? "
                "AND status = 'confirmed' AND deleted_at IS NULL)",
                (value, item_id, tracker_id),
            )
            if updated.rowcount != 1:
                raise ValueError("A purchase item is unavailable. Refresh Insights.")
            item = connection.execute(
                "SELECT r.merchant, i.raw_name, i.item_code FROM items i "
                "JOIN receipts r ON r.id = i.receipt_id WHERE i.id = ?",
                (item_id,),
            ).fetchone()
            remember = remember_item_name if field == "name" else remember_item_category
            remember(
                connection,
                tracker_id,
                item["merchant"],
                item["raw_name"],
                item["item_code"],
                value,
            )
