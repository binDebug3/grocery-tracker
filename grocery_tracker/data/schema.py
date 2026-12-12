"""Open the Grocery database and apply its versioned schema upgrades."""

from __future__ import annotations

import sqlite3
from pathlib import Path

DEFAULT_TRACKER = "legacy"
SCHEMA_VERSION = 9


def connect(data_dir: Path, *, initial_owner: str | None = None) -> sqlite3.Connection:
    """Open the local prototype database.

    Parameters
    ----------
    data_dir : Path
        Directory containing persistent service data.
    initial_owner : str or None
        Authentik subject to assign the imported tracker on its first startup.

    Returns
    -------
    sqlite3.Connection
        Database connection with named columns.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(data_dir / "grocery.sqlite")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    if (
        not initial_owner
        and connection.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
    ):
        return connection
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        initialize_schema(connection, initial_owner)
    return connection


def initialize_schema(
    connection: sqlite3.Connection, initial_owner: str | None
) -> None:
    """Upgrade the schema and assign the imported tracker in one transaction.

    Parameters
    ----------
    connection : sqlite3.Connection
        Database connection holding a write transaction.
    initial_owner : str or None
        Authentik subject chosen for the initial tracker.
    """
    existing_categories = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_categories'"
    ).fetchone()
    schema = """
        CREATE TABLE IF NOT EXISTS trackers (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL
        );
        INSERT OR IGNORE INTO trackers (id, name) VALUES ('legacy', 'Groceries');
        CREATE TABLE IF NOT EXISTS tracker_members (
            tracker_id TEXT NOT NULL REFERENCES trackers(id),
            user_id TEXT NOT NULL,
            email TEXT,
            role TEXT NOT NULL CHECK (role IN ('owner', 'member')),
            PRIMARY KEY (tracker_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS tracker_invites (
            token_hash TEXT PRIMARY KEY,
            tracker_id TEXT NOT NULL REFERENCES trackers(id),
            email TEXT NOT NULL,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS receipts (
            id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            merchant TEXT NOT NULL DEFAULT '',
            purchased_at TEXT NOT NULL DEFAULT '',
            street TEXT NOT NULL DEFAULT '',
            city TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT '',
            zip_code TEXT NOT NULL DEFAULT '',
            tax_cents INTEGER,
            total_cents INTEGER,
            receipt_image TEXT NOT NULL,
            groceries_image TEXT
        );
        CREATE TABLE IF NOT EXISTS price_details (
            item_id TEXT PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
            details TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            id TEXT PRIMARY KEY,
            receipt_id TEXT NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            raw_name TEXT NOT NULL,
            item_code TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            quantity TEXT NOT NULL,
            unit TEXT NOT NULL,
            price_cents INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS purchase_history_links (
            tracker_id TEXT NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            unit TEXT NOT NULL,
            group_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            PRIMARY KEY (tracker_id, name, unit)
        );
        CREATE TABLE IF NOT EXISTS rules (
            id TEXT PRIMARY KEY,
            merchant TEXT NOT NULL,
            match_text TEXT NOT NULL,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS item_categories (
            merchant TEXT NOT NULL,
            item_key TEXT NOT NULL,
            category TEXT NOT NULL,
            PRIMARY KEY (merchant, item_key)
        );
        CREATE TABLE IF NOT EXISTS item_names (
            merchant TEXT NOT NULL,
            item_key TEXT NOT NULL,
            name TEXT NOT NULL,
            PRIMARY KEY (merchant, item_key)
        );
        CREATE TABLE IF NOT EXISTS archived_categories (
            tracker_id TEXT NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            PRIMARY KEY (tracker_id, name)
        );
        CREATE TABLE IF NOT EXISTS tracker_ai_settings (
            tracker_id TEXT PRIMARY KEY REFERENCES trackers(id) ON DELETE CASCADE,
            enabled INTEGER NOT NULL DEFAULT 0,
            preview INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS tracker_merge_checks (
            tracker_id TEXT PRIMARY KEY REFERENCES trackers(id) ON DELETE CASCADE,
            revision TEXT NOT NULL,
            suggestions_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS restored_categories (
            tracker_id TEXT NOT NULL REFERENCES trackers(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            PRIMARY KEY (tracker_id, name)
        );
        CREATE TABLE IF NOT EXISTS receipt_parse_comparisons (
            receipt_id TEXT PRIMARY KEY REFERENCES receipts(id) ON DELETE CASCADE,
            parser_version TEXT,
            initial_parse_json TEXT,
            final_review_json TEXT,
            reviewed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS receipt_duplicate_dismissals (
            left_receipt_id TEXT NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
            right_receipt_id TEXT NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
            PRIMARY KEY (left_receipt_id, right_receipt_id)
        );
        CREATE TABLE IF NOT EXISTS receipt_enrichment (
            receipt_id TEXT PRIMARY KEY REFERENCES receipts(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS review_drafts (
            receipt_id TEXT PRIMARY KEY REFERENCES receipts(id) ON DELETE CASCADE,
            payload_json TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
        );
        CREATE TABLE IF NOT EXISTS ocr_results (
            id TEXT PRIMARY KEY,
            receipt_id TEXT NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
            engine TEXT NOT NULL,
            engine_version TEXT NOT NULL,
            status TEXT NOT NULL,
            lines_json TEXT NOT NULL,
            error TEXT NOT NULL DEFAULT '',
            extracted_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ocr_results_receipt_time
        ON ocr_results(receipt_id, extracted_at);
    """
    # executescript would commit the transaction before running the schema.
    for statement in schema.split(";"):
        if statement.strip():
            connection.execute(statement)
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
    if "kind" not in item_columns:
        connection.execute(
            "ALTER TABLE items ADD COLUMN kind TEXT NOT NULL DEFAULT 'purchase' "
            "CHECK (kind IN ('purchase', 'discount'))"
        )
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
    if existing_categories is None:
        for row in connection.execute(
            "SELECT r.tracker_id, r.merchant, i.raw_name, i.category FROM items i "
            "JOIN receipts r ON r.id = i.receipt_id "
            "WHERE i.kind = 'purchase' AND i.category != 'Uncategorized' "
            "ORDER BY r.uploaded_at, i.rowid"
        ):
            connection.execute(
                "INSERT INTO item_categories VALUES (?, ?, ?, ?) "
                "ON CONFLICT(tracker_id, merchant, item_key) DO UPDATE SET category=excluded.category",
                (
                    row["tracker_id"],
                    str(row["merchant"]).strip().casefold(),
                    f"text:{str(row['raw_name']).strip().casefold()}",
                    row["category"],
                ),
            )
    if initial_owner:
        connection.execute(
            "INSERT INTO tracker_members (tracker_id, user_id, role) "
            "SELECT ?, ?, 'owner' WHERE NOT EXISTS "
            "(SELECT 1 FROM tracker_members WHERE tracker_id = ? AND role = 'owner')",
            (DEFAULT_TRACKER, initial_owner, DEFAULT_TRACKER),
        )
    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
