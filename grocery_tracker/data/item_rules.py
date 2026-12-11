"""Manage tracker-scoped item names, categories, and matching rules."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from grocery_tracker.data.schema import DEFAULT_TRACKER
from grocery_tracker.receipts.receipt_parser import SMITHS_HEADER, parse_lines


def name_for_item(
    connection: sqlite3.Connection,
    merchant: str,
    item_code: str,
    raw_name: str,
    tracker_id: str = DEFAULT_TRACKER,
) -> str | None:
    """Find a name explicitly remembered for a store and item.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    merchant : str
        Receipt merchant.
    item_code : str
        Printed code, if present.
    raw_name : str
        Printed description.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    str | None
        Preferred name when a matching correction exists.
    """
    keys = [f"code:{item_code}"] if item_code else []
    keys.append(f"text:{raw_name.strip().casefold()}")
    for key in keys:
        row = connection.execute(
            "SELECT name FROM item_names WHERE tracker_id = ? "
            "AND merchant = ? AND item_key = ?",
            (tracker_id, merchant.strip().casefold(), key),
        ).fetchone()
        if row:
            return str(row["name"])
    return None


def category_for_item(
    connection: sqlite3.Connection,
    merchant: str,
    item_code: str,
    raw_name: str,
    tracker_id: str = DEFAULT_TRACKER,
) -> str | None:
    """Find a category confirmed for this store and printed item.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    merchant : str
        Receipt merchant.
    item_code : str
        Printed product code, if present.
    raw_name : str
        Printed item label.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    str | None
        Remembered category or an unambiguous match from confirmed purchases.
    """
    store_name = _category_store_key(merchant)
    smiths = store_name == "smiths"
    saved_merchant = merchant.strip().casefold()
    printed_name = _category_item_text(raw_name, smiths)
    keys = [f"code:{item_code}"] if item_code else []
    if printed_name:
        text_key = printed_name if smiths else raw_name.strip().casefold()
        keys.append(f"text:{text_key}")
    scopes: tuple[str, ...] = (saved_merchant,)
    if smiths and saved_merchant != "smiths":
        scopes = ("smiths", saved_merchant)
    for key in keys:
        for scope in scopes:
            row = connection.execute(
                "SELECT category FROM item_categories WHERE tracker_id = ? "
                "AND merchant = ? AND item_key = ?",
                (tracker_id, scope, key),
            ).fetchone()
            if row:
                return str(row["category"])
    if not store_name or not (printed_name or item_code):
        return None
    if smiths and printed_name:
        legacy = {
            row["category"]
            for row in connection.execute(
                "SELECT merchant, item_key, category FROM item_categories "
                "WHERE tracker_id = ? AND item_key LIKE 'text:%'",
                (tracker_id,),
            )
            if _category_store_key(row["merchant"]) == store_name
            and _category_item_text(row["item_key"][5:], smiths) == printed_name
        }
        if len(legacy) == 1:
            return legacy.pop()
    by_code: set[str] = set()
    by_text: set[str] = set()
    for row in connection.execute(
        "SELECT r.merchant, i.item_code, i.raw_name, i.category FROM items i "
        "JOIN receipts r ON r.id = i.receipt_id "
        "WHERE r.tracker_id = ? AND r.status = 'confirmed' AND r.deleted_at IS NULL "
        "AND i.kind = 'purchase' AND i.category != 'Uncategorized' "
        "AND ((? != '' AND i.item_code = ?) "
        "OR (? != '' AND (? OR replace(lower(i.raw_name), ' ', '') = ?)))",
        (
            tracker_id,
            item_code,
            item_code,
            printed_name,
            smiths,
            printed_name.replace(" ", ""),
        ),
    ):
        if _category_store_key(row["merchant"]) != store_name:
            continue
        saved_code = row["item_code"]
        if item_code and saved_code:
            if item_code == saved_code:
                by_code.add(row["category"])
        elif printed_name == _category_item_text(row["raw_name"], smiths):
            by_text.add(row["category"])
    categories = by_code or by_text
    if len(categories) == 1:
        return categories.pop()
    return None


def _category_item_text(raw_name: str, smiths: bool) -> str:
    """Normalize printed text for category memory.

    Parameters
    ----------
    raw_name : str
        Printed item label.
    smiths : bool
        Whether the label uses Smith's receipt markers.

    Returns
    -------
    str
        Comparable printed text.
    """
    words = raw_name.casefold().split()
    if smiths and len(words) > 1:
        if words[0] in {"wt", "ut"}:
            words = words[1:]
        if len(words) > 1 and words[-1] == "fv":
            words = words[:-1]
        if words == ["kro", "carrots"]:
            return "carrots"
    return " ".join(words)


def _category_store_key(merchant: str) -> str:
    """Normalize apostrophe and spacing differences for category matching.

    Parameters
    ----------
    merchant : str
        Saved or OCR-derived store name.

    Returns
    -------
    str
        Comparable merchant key.
    """
    if SMITHS_HEADER.fullmatch(merchant.strip()):
        return "smiths"
    return " ".join(merchant.casefold().replace("’", "").replace("'", "").split())


def list_categories(
    connection: sqlite3.Connection, tracker_id: str = DEFAULT_TRACKER
) -> list[str]:
    """List available built-in and user-created categories.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    list[str]
        Category names for receipt review.
    """
    defaults = {
        "Fruit",
        "Vegetables",
        "Meat",
        "Dairy",
        "Grains",
        "Snacks & sweets",
        "Beverages",
        "Pantry",
        "Frozen food",
        "Household",
        "Other",
        "Uncategorized",
    }
    saved = {
        str(row["category"])
        for row in connection.execute(
            "SELECT category FROM item_categories WHERE tracker_id = ? "
            "UNION SELECT i.category FROM items i JOIN receipts r "
            "ON r.id = i.receipt_id WHERE r.tracker_id = ? AND i.kind = 'purchase' "
            "UNION SELECT category FROM rules WHERE tracker_id = ? "
            "UNION SELECT name FROM restored_categories WHERE tracker_id = ?",
            (tracker_id, tracker_id, tracker_id, tracker_id),
        )
    }
    archived = set(list_archived_categories(connection, tracker_id))
    return sorted((defaults | saved) - archived, key=str.casefold)


def list_archived_categories(
    connection: sqlite3.Connection, tracker_id: str
) -> list[str]:
    """List category labels retired from new purchases.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker whose retired choices are requested.

    Returns
    -------
    list[str]
        Archived labels in alphabetical order.
    """
    return [
        str(row["name"])
        for row in connection.execute(
            "SELECT name FROM archived_categories WHERE tracker_id = ? "
            "ORDER BY name COLLATE NOCASE",
            (tracker_id,),
        )
    ]


def category_item_counts(
    connection: sqlite3.Connection, tracker_id: str
) -> dict[str, int]:
    """Count saved item rows by category, including receipts in Trash.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker whose saved rows are counted.

    Returns
    -------
    dict[str, int]
        Category names mapped to saved item counts.
    """
    return {
        row["category"]: row["total"]
        for row in connection.execute(
            "SELECT i.category, COUNT(*) AS total FROM items i JOIN receipts r "
            "ON r.id = i.receipt_id WHERE r.tracker_id = ? AND i.kind = 'purchase' "
            "GROUP BY i.category",
            (tracker_id,),
        )
    }


def set_category_archived(
    connection: sqlite3.Connection,
    tracker_id: str,
    name: str,
    archived: bool,
    expected_count: int | None = None,
) -> None:
    """Archive or restore a category and optionally uncategorize saved items.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current tracker settings transaction.
    tracker_id : str
        Tracker whose choices are being edited.
    name : str
        Existing category label.
    archived : bool
        Whether to hide or restore the category.
    expected_count : int or None
        Number of items confirmed for moving, or None to keep their labels.
    """
    if name == "Uncategorized" or not name:
        raise ValueError("Select an editable category")
    if archived:
        if name not in list_categories(connection, tracker_id):
            raise ValueError("Select an active category")
        if expected_count is not None:
            if (
                category_item_counts(connection, tracker_id).get(name, 0)
                != expected_count
            ):
                raise ValueError("Item count changed. Check the count and try again.")
            connection.execute(
                "UPDATE items SET category = 'Uncategorized' WHERE category = ? "
                "AND receipt_id IN (SELECT id FROM receipts WHERE tracker_id = ?)",
                (name, tracker_id),
            )
        connection.execute(
            "INSERT INTO archived_categories (tracker_id, name) VALUES (?, ?)",
            (tracker_id, name),
        )
    else:
        restored = connection.execute(
            "DELETE FROM archived_categories WHERE tracker_id = ? AND name = ?",
            (tracker_id, name),
        )
        if restored.rowcount:
            connection.execute(
                "INSERT OR IGNORE INTO restored_categories VALUES (?, ?)",
                (tracker_id, name),
            )


def remember_item_name(
    connection: sqlite3.Connection,
    tracker_id: str,
    merchant: str,
    raw_name: str,
    item_code: str | None,
    name: str,
) -> None:
    """Save the preferred name under both available printed identifiers.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current purchase update transaction.
    tracker_id : str
        Tracker owning the purchase.
    merchant : str
        Saved store name.
    raw_name : str
        Printed item description used when the code changes.
    item_code : str or None
        Printed product code used when the description changes.
    name : str
        Preferred item name.
    """
    keys = []
    if item_code:
        keys.append(f"code:{item_code}")
    if raw_name.strip():
        keys.append(f"text:{raw_name.strip().casefold()}")
    connection.executemany(
        "INSERT INTO item_names VALUES (?, ?, ?, ?) "
        "ON CONFLICT(tracker_id, merchant, item_key) DO UPDATE SET name=excluded.name",
        [(tracker_id, merchant.strip().casefold(), key, name) for key in keys],
    )


def remember_item_category(
    connection: sqlite3.Connection,
    tracker_id: str,
    merchant: str,
    raw_name: str,
    item_code: str | None,
    category: str,
) -> None:
    """Record a human-confirmed category for future receipts.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current purchase update transaction.
    tracker_id : str
        Tracker owning the purchase.
    merchant : str
        Saved store name.
    raw_name : str
        Printed item description.
    item_code : str or None
        Printed product code.
    category : str
        Confirmed category.
    """
    smiths = _category_store_key(merchant) == "smiths"
    scope = "smiths" if smiths else merchant.strip().casefold()
    text = (
        _category_item_text(raw_name, smiths) if smiths else raw_name.strip().casefold()
    )
    item_key = f"code:{item_code}" if item_code else f"text:{text}"
    if smiths and not item_code:
        aliases = [
            (tracker_id, row["merchant"], row["item_key"])
            for row in connection.execute(
                "SELECT merchant, item_key FROM item_categories "
                "WHERE tracker_id = ? AND item_key LIKE 'text:%'",
                (tracker_id,),
            )
            if _category_store_key(row["merchant"]) == scope
            and _category_item_text(row["item_key"][5:], smiths) == text
            and (row["merchant"], row["item_key"]) != (scope, item_key)
        ]
        connection.executemany(
            "DELETE FROM item_categories WHERE tracker_id = ? "
            "AND merchant = ? AND item_key = ?",
            aliases,
        )
    if category == "Uncategorized":
        connection.execute(
            "DELETE FROM item_categories WHERE tracker_id = ? "
            "AND merchant = ? AND item_key = ?",
            (tracker_id, scope, item_key),
        )
    else:
        connection.execute(
            "INSERT INTO item_categories VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tracker_id, merchant, item_key) "
            "DO UPDATE SET category=excluded.category",
            (tracker_id, scope, item_key, category),
        )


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


def match_rule(
    connection: sqlite3.Connection,
    merchant: str,
    raw_name: str,
    item_code: str = "",
    tracker_id: str = DEFAULT_TRACKER,
) -> dict[str, Any] | None:
    """Find the best enabled rule for a printed line.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    merchant : str
        Printed merchant name.
    raw_name : str
        Printed item description or code.
    item_code : str
        Separately extracted printed code.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    dict[str, Any] | None
        Matching rule, if any.
    """
    normalized = raw_name.casefold()
    candidates = list_rules(connection, tracker_id)
    matches = [
        rule
        for rule in candidates
        if rule["enabled"]
        and (
            rule["match_text"].casefold() in normalized
            or (item_code and rule["match_text"] in item_code)
        )
        and (not rule["merchant"] or rule["merchant"].casefold() == merchant.casefold())
    ]
    matches.sort(
        key=lambda rule: (bool(rule["merchant"]), len(rule["match_text"])), reverse=True
    )
    return matches[0] if matches else None
