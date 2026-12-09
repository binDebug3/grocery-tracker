"""Build editable receipt suggestions from OCR, item rules, and the catalog."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from grocery_tracker.data import catalog
from grocery_tracker.data.item_rules import (
    category_for_item,
    list_archived_categories,
    match_rule,
    name_for_item,
)
from grocery_tracker.receipts.receipt_parser import parse_lines


def build_receipt_suggestions(
    connection: sqlite3.Connection,
    lines: list[dict[str, Any]],
    tracker_id: str,
) -> dict[str, Any]:
    """Enrich the deterministic parse with names and categories.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    lines : list[dict[str, Any]]
        Saved OCR lines and their evidence.
    tracker_id : str
        Tracker whose item rules and categories apply.

    Returns
    -------
    dict[str, Any]
        Parsed receipt fields and enriched item suggestions.
    """
    suggestions = parse_lines(lines)
    archived = set(list_archived_categories(connection, tracker_id))
    for item in suggestions["items"]:
        merchant = suggestions["merchant"]
        remembered_name = name_for_item(
            connection,
            merchant,
            item["item_code"],
            item["raw_name"],
            tracker_id,
        )
        rule = match_rule(
            connection,
            merchant,
            item["raw_name"],
            item["item_code"],
            tracker_id,
        )
        products = (
            local_catalog_products(connection, item["item_code"])
            if item["item_code"]
            else []
        )
        candidate = catalog.catalog_candidate(
            item["raw_name"], item["item_code"], products
        )
        product = catalog.best_catalog_name(
            item["raw_name"], item["item_code"], products
        )
        if rule:
            item["category"] = rule["category"]
        if remembered_name:
            item["name"] = remembered_name
            item["name_source"] = "remembered"
        elif rule:
            item["name"] = rule["name"]
            item["name_source"] = "rule"
        elif product:
            item["name"] = product["name"]
            item["name_source"] = product["source"]
            item["name_match_score"] = product["score"]
        elif not remembered_name and not rule:
            expanded = catalog.readable_printed_name(item["raw_name"])
            if expanded:
                item["name"] = expanded
                item["name_source"] = "printed_text"
            elif candidate:
                item["catalog_candidate"] = candidate
        remembered = category_for_item(
            connection,
            suggestions["merchant"],
            item["item_code"],
            item["raw_name"],
            tracker_id,
        )
        if remembered:
            item["category"] = remembered
        if item.get("category") in archived:
            item["category"] = "Uncategorized"
    return suggestions


def local_catalog_products(
    connection: sqlite3.Connection, printed_code: str
) -> list[dict[str, str]]:
    """Read indexed products for a printed code and safe repair.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    printed_code : str
        OCR code.

    Returns
    -------
    list[dict[str, str]]
        Local candidate products.
    """
    database = connection.execute("PRAGMA database_list").fetchone()
    if database is None:
        return []
    return catalog.lookup_products(Path(str(database[2])).parent, printed_code)
