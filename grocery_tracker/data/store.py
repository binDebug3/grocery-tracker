"""Persist grocery receipts, images, corrections, and reusable rules."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import sqlite3
import uuid
from collections.abc import Generator
from datetime import date
from pathlib import Path
from typing import Any

from grocery_tracker.data import schema
from grocery_tracker.data.item_rules import remember_item_category, remember_item_name
from grocery_tracker.receipts.receipt_parser import (
    PARSER_VERSION,
    WEIGHT_UNITS,
)
from grocery_tracker.receipts.receipt_suggestions import build_receipt_suggestions

connect = schema.connect
DEFAULT_TRACKER = schema.DEFAULT_TRACKER

MAX_IMAGE_BYTES = 15 * 1024 * 1024


class ReviewConflict(Exception):
    """Signal that a receipt changed after the editor loaded it."""


def save_ocr_result(
    connection: sqlite3.Connection,
    receipt_id: str,
    engine: str,
    engine_version: str,
    lines: list[dict[str, Any]],
    error: str = "",
) -> None:
    """Save an OCR attempt without changing confirmed purchase data.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Receipt identifier.
    engine : str
        OCR implementation name.
    engine_version : str
        Installed OCR version.
    lines : list[dict[str, Any]]
        Recognized text lines with positions and confidence.
    error : str
        Processing error, if recognition failed.
    """
    connection.execute(
        "INSERT INTO ocr_results "
        "(id, receipt_id, engine, engine_version, status, lines_json, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            str(uuid.uuid4()),
            receipt_id,
            engine,
            engine_version,
            "failed" if error else "completed",
            json.dumps(lines),
            error,
        ),
    )
    if not error:
        tracker = connection.execute(
            "SELECT tracker_id FROM receipts WHERE id = ?", (receipt_id,)
        ).fetchone()
        suggestions = build_receipt_suggestions(
            connection, lines, tracker["tracker_id"]
        )
        record_initial_parse(connection, receipt_id, suggestions)
    connection.commit()


def record_initial_parse(
    connection: sqlite3.Connection, receipt_id: str, parsed: dict[str, Any]
) -> None:
    """Store the first automatic suggestions before human review.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current OCR or review transaction.
    receipt_id : str
        Receipt whose parse was recorded.
    parsed : dict[str, Any]
        Enriched suggestions for the OCR attempt.
    """
    connection.execute(
        "INSERT INTO receipt_parse_comparisons "
        "(receipt_id, parser_version, initial_parse_json) VALUES (?, ?, ?) "
        "ON CONFLICT(receipt_id) DO UPDATE SET parser_version=excluded.parser_version, "
        "initial_parse_json=excluded.initial_parse_json "
        "WHERE receipt_parse_comparisons.initial_parse_json IS NULL",
        (receipt_id, PARSER_VERSION, json.dumps(parsed, ensure_ascii=False)),
    )


def save_image(data_dir: Path, encoded: str) -> str:
    """Validate and save an uploaded image without modifying the original.

    Parameters
    ----------
    data_dir : Path
        Persistent service data directory.
    encoded : str
        Base64-encoded image bytes.

    Returns
    -------
    str
        Content-addressed relative image path.
    """
    try:
        content = base64.b64decode(encoded, validate=True)
    except binascii.Error as error:
        raise ValueError("Image is not valid base64") from error
    if not content or len(content) > MAX_IMAGE_BYTES:
        raise ValueError("Image must be between 1 byte and 15 MB")
    if content.startswith(b"\xff\xd8\xff"):
        extension = ".jpg"
    elif content.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = ".png"
    elif content[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1"):
        extension = ".heic"
    else:
        raise ValueError("Use a JPEG, PNG, or HEIC image")
    digest = hashlib.sha256(content).hexdigest()
    relative = f"images/{digest}{extension}"
    target = data_dir / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(content)
    return relative


def create_receipt(
    connection: sqlite3.Connection,
    receipt_image: str | None,
    groceries_image: str | None,
    tracker_id: str = DEFAULT_TRACKER,
) -> str:
    """Create an uploaded receipt or a photo-free receipt ready for review.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_image : str or None
        Relative original receipt image path, or None for manual entry.
    groceries_image : str | None
        Optional relative grocery photo path.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    str
        New receipt identifier.
    """
    receipt_id = str(uuid.uuid4())
    status = "uploaded" if receipt_image else "needs_review"
    connection.execute(
        "INSERT INTO receipts (id, status, receipt_image, groceries_image, tracker_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (receipt_id, status, receipt_image or "", groceries_image, tracker_id),
    )
    connection.commit()
    return receipt_id


def find_receipt_photo(
    connection: sqlite3.Connection, tracker_id: str, receipt_image: str
) -> str | None:
    """Find an active receipt with the same content-addressed photo.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker to search.
    receipt_image : str
        Relative path based on the image bytes.

    Returns
    -------
    str or None
        Matching receipt ID, preferring a confirmed receipt.
    """
    row = connection.execute(
        "SELECT id FROM receipts WHERE tracker_id = ? AND receipt_image = ? "
        "AND deleted_at IS NULL ORDER BY status = 'confirmed' DESC, uploaded_at, id LIMIT 1",
        (tracker_id, receipt_image),
    ).fetchone()
    return str(row["id"]) if row else None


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
                    ELSE json_extract(p.initial_parse_json, '$.merchant') END AS merchant,
                CASE WHEN r.status = 'confirmed' THEN r.purchased_at
                    ELSE json_extract(p.initial_parse_json, '$.purchased_at') END AS purchased_at,
                CASE WHEN r.status = 'confirmed' THEN r.total_cents
                    ELSE json_extract(p.initial_parse_json, '$.total_cents') END AS total_cents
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


def list_receipts(
    connection: sqlite3.Connection, tracker_id: str = DEFAULT_TRACKER
) -> list[dict[str, Any]]:
    """List receipts from newest to oldest.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    list[dict[str, Any]]
        Receipt summaries.
    """
    rows = connection.execute(
        "SELECT r.id, r.status, r.uploaded_at, r.merchant, r.purchased_at, "
        "r.city, r.state, r.total_cents, r.receipt_image, r.deleted_at, "
        "d.updated_at AS draft_updated_at FROM receipts r "
        "LEFT JOIN review_drafts d ON d.receipt_id = r.id "
        "WHERE r.tracker_id = ? ORDER BY r.uploaded_at DESC, r.id DESC",
        (tracker_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def search_receipt_lines(
    connection: sqlite3.Connection, tracker_id: str, query: str
) -> list[str]:
    """Find receipts with matching saved line names, codes, or amounts.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.
    query : str
        Case-insensitive literal search text.

    Returns
    -------
    list of str
        Identifiers of matching receipts.
    """
    query = query.strip().lower()
    if not query:
        return []
    connection.create_function("receipt_search_lower", 1, str.lower, deterministic=True)
    rows = connection.execute(
        "SELECT DISTINCT r.id FROM receipts r JOIN items i ON i.receipt_id = r.id "
        "WHERE r.tracker_id = ? AND (instr(receipt_search_lower(i.name), ?) > 0 "
        "OR instr(receipt_search_lower(i.raw_name), ?) > 0 "
        "OR instr(receipt_search_lower(i.item_code), ?) > 0 "
        "OR instr(printf('%.2f', i.price_cents / 100.0), ?) > 0)",
        (tracker_id, query, query, query, query.removeprefix("$") or query),
    )
    return [row["id"] for row in rows]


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


def list_uploaded_receipt_ids(connection: sqlite3.Connection) -> list[str]:
    """Find saved receipts that have not entered processing.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    Returns
    -------
    list[str]
        Receipt identifiers awaiting a workflow.
    """
    rows = connection.execute(
        "SELECT id FROM receipts WHERE status = 'uploaded' AND deleted_at IS NULL "
        "ORDER BY uploaded_at"
    ).fetchall()
    return [str(row["id"]) for row in rows]


POUNDS_PER_UNIT = {"lb": 1.0, "oz": 1 / 16, "kg": 1 / 0.45359237, "g": 1 / 453.59237}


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
        "SELECT id, merchant, purchased_at, street, city, state, zip_code, total_cents "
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
                "SELECT id, raw_name, name, category, quantity, unit, price_cents, item_code "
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
    return result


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


def suggest_receipt_addresses(
    connection: sqlite3.Connection,
    tracker_id: str,
    receipt_id: str,
    fields: dict[str, Any],
) -> list[dict[str, str]]:
    """Find prior confirmed addresses matching the receipt's current fields.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker to search.
    receipt_id : str
        Receipt to exclude from its own suggestions.
    fields : dict
        Current merchant and address fields in the editor.

    Returns
    -------
    list of dict
        Distinct saved addresses, most recently used first.
    """
    address_fields = ("street", "city", "state", "zip_code")
    merchant = str(fields.get("merchant", "")).strip().casefold()
    if not merchant or str(fields.get("street", "")).strip():
        return []
    filters = {
        field: str(fields.get(field, "")).strip().casefold()
        for field in address_fields[1:]
    }
    matches: dict[tuple[str, ...], dict[str, str]] = {}
    for row in connection.execute(
        "SELECT merchant, street, city, state, zip_code FROM receipts "
        "WHERE tracker_id = ? AND id != ? AND status = 'confirmed' "
        "AND deleted_at IS NULL AND street != '' "
        "ORDER BY purchased_at DESC, uploaded_at DESC, id DESC",
        (tracker_id, receipt_id),
    ):
        if row["merchant"].strip().casefold() != merchant:
            continue
        address = {field: row[field].strip() for field in address_fields}
        if not address["street"] or any(
            value and address[field].casefold() != value
            for field, value in filters.items()
        ):
            continue
        key = tuple(address[field].casefold() for field in address_fields)
        matches.setdefault(key, address)
    return list(matches.values())


def get_receipt(
    connection: sqlite3.Connection, receipt_id: str
) -> dict[str, Any] | None:
    """Read one receipt and its purchase lines.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Receipt identifier.

    Returns
    -------
    dict[str, Any] | None
        Receipt and items, or None when absent.
    """
    row = connection.execute(
        "SELECT * FROM receipts WHERE id = ?", (receipt_id,)
    ).fetchone()
    if row is None:
        return None
    result = dict(row)
    draft_row = connection.execute(
        "SELECT payload_json, updated_at FROM review_drafts WHERE receipt_id = ?",
        (receipt_id,),
    ).fetchone()
    result["draft"] = (
        {
            "payload": json.loads(draft_row["payload_json"]),
            "updated_at": draft_row["updated_at"],
        }
        if draft_row is not None and result["deleted_at"] is None
        else None
    )
    result["items"] = [
        dict(item)
        for item in connection.execute(
            "SELECT * FROM items WHERE receipt_id = ? ORDER BY position",
            (receipt_id,),
        )
    ]
    ocr_row = connection.execute(
        "SELECT engine, engine_version, status, lines_json, error, extracted_at "
        "FROM ocr_results WHERE receipt_id = ? "
        "ORDER BY extracted_at DESC, rowid DESC LIMIT 1",
        (receipt_id,),
    ).fetchone()
    result["ocr"] = None
    if ocr_row is not None:
        result["ocr"] = dict(ocr_row)
        result["ocr"]["lines"] = json.loads(result["ocr"].pop("lines_json"))
    result["suggestions"] = None
    enrichment = connection.execute(
        "SELECT status FROM receipt_enrichment WHERE receipt_id = ?", (receipt_id,)
    ).fetchone()
    result["catalog_status"] = str(enrichment["status"]) if enrichment else None
    if result["ocr"] and result["ocr"]["status"] == "completed":
        result["suggestions"] = build_receipt_suggestions(
            connection, result["ocr"]["lines"], result["tracker_id"]
        )
    return result


def save_review_draft(
    connection: sqlite3.Connection,
    receipt_id: str,
    payload: dict[str, Any],
    *,
    tracker_id: str | None = None,
) -> bool:
    """Persist incomplete review fields without confirming a purchase.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Receipt under review.
    payload : dict[str, Any]
        Editable form values, including incomplete item prices.

    tracker_id : str or None
        Tracker scope for an authorized request.

    Returns
    -------
    bool
        Whether an active unconfirmed receipt was found.
    """
    items = payload.get("items")
    if not isinstance(items, list) or len(items) > 300:
        raise ValueError("Draft items must be a list of at most 300 entries")
    encoded = json.dumps(payload, ensure_ascii=False)
    if len(encoded.encode("utf-8")) > 200_000:
        raise ValueError("Review draft is too large")
    with connection:
        result = connection.execute(
            "INSERT INTO review_drafts (receipt_id, payload_json) "
            "SELECT id, ? FROM receipts WHERE id = ? AND deleted_at IS NULL "
            "AND tracker_id = COALESCE(?, tracker_id) AND status != 'confirmed' "
            "ON CONFLICT(receipt_id) DO UPDATE SET payload_json=excluded.payload_json, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%fZ', 'now')",
            (encoded, receipt_id, tracker_id),
        )
    return result.rowcount == 1


def set_receipt_trashed(
    connection: sqlite3.Connection,
    receipt_id: str,
    trashed: bool,
    *,
    tracker_id: str | None = None,
) -> bool:
    """Move a receipt into or out of recoverable trash.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Target receipt.
    trashed : bool
        Whether to hide the receipt from active views.

    tracker_id : str or None
        Tracker scope for an authorized request.

    Returns
    -------
    bool
        Whether the target receipt existed.
    """
    with connection:
        result = connection.execute(
            "UPDATE receipts SET deleted_at = "
            "CASE WHEN ? THEN strftime('%Y-%m-%dT%H:%M:%fZ', 'now') ELSE NULL END "
            ", revision = revision + 1 WHERE id = ? "
            "AND tracker_id = COALESCE(?, tracker_id)",
            (trashed, receipt_id, tracker_id),
        )
    return result.rowcount > 0


def set_catalog_status(
    connection: sqlite3.Connection, receipt_id: str, status: str
) -> None:
    """Record asynchronous catalog enrichment progress.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Receipt being enriched.
    status : str
        Processing state.
    """
    connection.execute(
        "INSERT INTO receipt_enrichment (receipt_id, status) VALUES (?, ?) "
        "ON CONFLICT(receipt_id) DO UPDATE SET status=excluded.status, "
        "updated_at=CURRENT_TIMESTAMP",
        (receipt_id, status),
    )
    connection.commit()


def save_review(
    connection: sqlite3.Connection,
    receipt_id: str,
    payload: dict[str, Any],
    *,
    tracker_id: str | None = None,
) -> bool:
    """Save a human-reviewed purchase without changing its original image.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Receipt identifier.
    payload : dict[str, Any]
        Reviewed header and item fields.

    tracker_id : str or None
        Tracker scope for an authorized request.

    Returns
    -------
    bool
        Whether the receipt existed.
    """
    receipt = get_receipt(connection, receipt_id)
    if (
        receipt is None
        or receipt["deleted_at"] is not None
        or (tracker_id is not None and receipt["tracker_id"] != tracker_id)
    ):
        return False
    revision = receipt["revision"]
    conflict = (
        "This receipt changed. Reopen it to review the latest version before saving."
    )
    if payload.get("revision", revision) != revision:
        raise ReviewConflict(conflict)
    items = payload.get("items", [])
    if not isinstance(items, list) or len(items) > 300:
        raise ValueError("Items must be a list of at most 300 entries")
    total = payload.get("total_cents")
    if total is not None and (not isinstance(total, int) or total < 0):
        raise ValueError("Total must be a nonnegative number of cents")
    tax = payload.get("tax_cents")
    if tax is not None and (not isinstance(tax, int) or tax < 0):
        raise ValueError("Tax must be a nonnegative number of cents")
    clean_items = []
    remembered_items = []
    merchant = str(payload.get("merchant", ""))[:200]
    code_lengths = {4, 10, 11, 12, 13, 14}
    costco = merchant.strip().casefold() in {"costco", "costco wholesale"}
    if costco:
        code_lengths.update({5, 6, 7})
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Each item must be an object")
        kind = item.get("kind", "purchase")
        if kind not in ("purchase", "discount"):
            raise ValueError("Invalid line item kind")
        price = item.get("price_cents", 0)
        if type(price) is not int or (price >= 0 if kind == "discount" else price < 0):
            if kind == "discount":
                raise ValueError("Discount price must be negative cents")
            raise ValueError("Item price must be nonnegative cents")
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("Each item needs a name")
        if kind == "discount":
            clean_items.append((name[:200], "", name[:200], "", "", "", price, kind))
            remembered_items.append(False)
            continue
        item_code = str(item.get("item_code", ""))[:14]
        if item_code and (
            not item_code.isdigit() or len(item_code) not in code_lengths
        ):
            lengths = "4 to 7 or 10 to 14" if costco else "4 or 10 to 14"
            raise ValueError(f"Item codes must contain {lengths} digits")
        category = str(item.get("category", "Uncategorized")).strip()[:80]
        if not category:
            raise ValueError("Each item needs a category")
        clean_items.append(
            (
                str(item.get("raw_name", name))[:200],
                item_code,
                name[:200],
                category,
                str(item.get("quantity", "1"))[:30],
                str(item.get("unit", "each"))[:30],
                price,
                kind,
            )
        )
        remembered_items.append(
            item.get("remember_name") is True
            and name != str(item.get("raw_name", name)).strip()
        )
    tracker_id = receipt["tracker_id"]
    fields = (
        merchant,
        str(payload.get("purchased_at", ""))[:40],
        str(payload.get("street", ""))[:200],
        str(payload.get("city", ""))[:100],
        str(payload.get("state", ""))[:40],
        str(payload.get("zip_code", ""))[:20],
        tax,
        total,
    )
    with connection:
        updated = connection.execute(
            "UPDATE receipts SET merchant=?, purchased_at=?, street=?, city=?, "
            "state=?, zip_code=?, tax_cents=?, total_cents=?, "
            "status='confirmed', revision=revision+1 "
            "WHERE id=? AND tracker_id=? AND revision=? AND deleted_at IS NULL",
            (*fields, receipt_id, tracker_id, revision),
        )
        if updated.rowcount != 1:
            raise ReviewConflict(conflict)
        if receipt["status"] != "confirmed" and receipt["suggestions"] is not None:
            record_initial_parse(connection, receipt_id, receipt["suggestions"])
        reviewed: dict[str, Any] = dict(
            zip(
                (
                    "merchant",
                    "purchased_at",
                    "street",
                    "city",
                    "state",
                    "zip_code",
                    "tax_cents",
                    "total_cents",
                ),
                fields,
                strict=True,
            )
        )
        reviewed["items"] = [
            dict(
                zip(
                    (
                        "raw_name",
                        "item_code",
                        "name",
                        "category",
                        "quantity",
                        "unit",
                        "price_cents",
                        "kind",
                    ),
                    item,
                    strict=True,
                )
            )
            for item in clean_items
        ]
        connection.execute(
            "INSERT INTO receipt_parse_comparisons (receipt_id, final_review_json, reviewed_at) "
            "VALUES (?, ?, CURRENT_TIMESTAMP) ON CONFLICT(receipt_id) DO UPDATE SET "
            "final_review_json = excluded.final_review_json, reviewed_at = excluded.reviewed_at",
            (receipt_id, json.dumps(reviewed, ensure_ascii=False)),
        )
        connection.execute(
            "DELETE FROM review_drafts WHERE receipt_id = ?", (receipt_id,)
        )
        connection.execute("DELETE FROM items WHERE receipt_id=?", (receipt_id,))
        for position, item in enumerate(clean_items):
            connection.execute(
                "INSERT INTO items (id, receipt_id, position, raw_name, item_code, "
                "name, category, quantity, unit, price_cents, kind) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), receipt_id, position, *item),
            )
            raw_name, item_code, _, category, _, _, _, kind = item
            if kind == "discount":
                continue
            if remembered_items[position]:
                remember_item_name(
                    connection, tracker_id, merchant, raw_name, item_code, item[2]
                )
            remember_item_category(
                connection, tracker_id, merchant, raw_name, item_code, category
            )
    return True


def to_json(value: Any) -> bytes:
    """Encode a value for an HTTP JSON response.

    Parameters
    ----------
    value : Any
        JSON-serializable value.

    Returns
    -------
    bytes
        UTF-8 JSON.
    """
    return json.dumps(value, separators=(",", ":")).encode("utf-8")
