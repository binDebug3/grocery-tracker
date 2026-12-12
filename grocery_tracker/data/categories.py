"""Manage the categories available to a tracker."""

from __future__ import annotations

import sqlite3

from grocery_tracker.data.schema import DEFAULT_TRACKER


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
