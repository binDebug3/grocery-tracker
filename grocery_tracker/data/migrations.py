"""Upgrade legacy receipt and tracker data in the schema transaction."""

from __future__ import annotations

import sqlite3


def add_receipt_and_item_fields(connection: sqlite3.Connection) -> None:
    """Add receipt and item fields introduced after the initial schema.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open database holding the schema upgrade transaction.
    """
    columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(receipts)").fetchall()
    }
    if "tax_cents" not in columns:
        connection.execute("ALTER TABLE receipts ADD COLUMN tax_cents INTEGER")
    if "deleted_at" not in columns:
        connection.execute("ALTER TABLE receipts ADD COLUMN deleted_at TEXT")
    if "revision" not in columns:
        connection.execute(
            "ALTER TABLE receipts ADD COLUMN revision INTEGER NOT NULL DEFAULT 0"
        )
    connection.execute(
        "CREATE TRIGGER IF NOT EXISTS receipt_revision_after_item_edit "
        "AFTER UPDATE OF name, category ON items "
        "WHEN OLD.name != NEW.name OR OLD.category != NEW.category "
        "BEGIN UPDATE receipts SET revision = revision + 1 "
        "WHERE id = NEW.receipt_id; END"
    )
    item_columns = {
        str(row["name"])
        for row in connection.execute("PRAGMA table_info(items)").fetchall()
    }
    if "item_code" not in item_columns:
        connection.execute(
            "ALTER TABLE items ADD COLUMN item_code TEXT NOT NULL DEFAULT ''"
        )
    if "excluded_from_spending" not in item_columns:
        connection.execute(
            "ALTER TABLE items ADD COLUMN excluded_from_spending INTEGER "
            "NOT NULL DEFAULT 0 CHECK (excluded_from_spending IN (0, 1))"
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS items_spending_exclusions ON items(receipt_id) "
        "WHERE excluded_from_spending = 1"
    )
    if "kind" not in item_columns:
        connection.execute(
            "ALTER TABLE items ADD COLUMN kind TEXT NOT NULL DEFAULT 'purchase' "
            "CHECK (kind IN ('purchase', 'discount'))"
        )


def add_tracker_scope(connection: sqlite3.Connection) -> None:
    """Assign legacy records to the imported tracker.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open database holding the schema upgrade transaction.
    """
    for table in ("receipts", "rules", "item_names", "item_categories"):
        table_columns = connection.execute(f"PRAGMA table_info({table})")
        if any(row["name"] == "tracker_id" for row in table_columns):
            continue
        if table in {"receipts", "rules"}:
            connection.execute(
                f"ALTER TABLE {table} ADD COLUMN tracker_id "
                "TEXT NOT NULL DEFAULT 'legacy'"
            )
        else:
            value_column = "name" if table == "item_names" else "category"
            connection.execute(f"ALTER TABLE {table} RENAME TO old_{table}")
            connection.execute(
                f"CREATE TABLE {table} (tracker_id TEXT NOT NULL REFERENCES "
                "trackers(id), merchant TEXT NOT NULL, item_key TEXT NOT NULL, "
                f"{value_column} TEXT NOT NULL, "
                "PRIMARY KEY (tracker_id, merchant, item_key))"
            )
            connection.execute(
                f"INSERT INTO {table} SELECT 'legacy', merchant, item_key, "
                f"{value_column} FROM old_{table}"
            )
            connection.execute(f"DROP TABLE old_{table}")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS receipts_tracker ON receipts(tracker_id)"
    )


def restore_learned_categories(connection: sqlite3.Connection) -> None:
    """Rebuild learned categories from previously confirmed purchases.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open database holding the schema upgrade transaction.
    """
    for row in connection.execute(
        "SELECT r.tracker_id, r.merchant, i.raw_name, i.category FROM items i "
        "JOIN receipts r ON r.id = i.receipt_id "
        "WHERE i.kind = 'purchase' AND i.category != 'Uncategorized' "
        "ORDER BY r.uploaded_at, i.rowid"
    ):
        connection.execute(
            "INSERT INTO item_categories VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tracker_id, merchant, item_key) DO UPDATE SET "
            "category=excluded.category",
            (
                row["tracker_id"],
                str(row["merchant"]).strip().casefold(),
                f"text:{str(row['raw_name']).strip().casefold()}",
                row["category"],
            ),
        )
