"""Manage tracker-scoped item names, categories, and matching rules."""

from __future__ import annotations

import sqlite3
from typing import Any

from grocery_tracker.data.categories import (
    category_item_counts,
    list_archived_categories,
    list_categories,
    set_category_archived,
)
from grocery_tracker.data.rule_admin import (
    change_rule,
    create_rule,
    list_learned_rules,
    list_rule_suggestions,
    list_rules,
    rule_fields,
)
from grocery_tracker.data.schema import DEFAULT_TRACKER
from grocery_tracker.receipts.receipt_parser import SMITHS_HEADER

__all__ = [
    "category_for_item",
    "category_item_counts",
    "change_rule",
    "create_rule",
    "list_archived_categories",
    "list_categories",
    "list_learned_rules",
    "list_rule_suggestions",
    "list_rules",
    "match_rule",
    "name_for_item",
    "remember_item_category",
    "remember_item_name",
    "rule_fields",
    "set_category_archived",
]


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
        legacy: set[str] = {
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
    return _category_from_purchases(
        connection, tracker_id, store_name, item_code, printed_name
    )


def _category_from_purchases(
    connection: sqlite3.Connection,
    tracker_id: str,
    store_name: str,
    item_code: str,
    printed_name: str,
) -> str | None:
    """Look for an unambiguous category among past confirmed purchases.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker whose purchases are eligible.
    store_name : str
        Normalized merchant key.
    item_code : str
        Printed product code, if any.
    printed_name : str
        Normalized printed item name.

    Returns
    -------
    str or None
        Category from a unique match by code or printed text.
    """
    smiths = store_name == "smiths"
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
