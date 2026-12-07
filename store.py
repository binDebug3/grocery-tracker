"""Persist grocery receipts, images, corrections, and reusable rules."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import math
import sqlite3
import uuid
from datetime import date
from pathlib import Path
from typing import Any

import catalog
from receipt_parser import PARSER_VERSION, SMITHS_HEADER, WEIGHT_UNITS, parse_lines

DEFAULT_TRACKER = "legacy"
SCHEMA_VERSION = 6
MAX_IMAGE_BYTES = 15 * 1024 * 1024


class ReviewConflict(Exception):
    """Signal that a receipt changed after the editor loaded it."""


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
            "WHERE i.category != 'Uncategorized' "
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
        record_initial_parse(connection, receipt_id, parse_lines(lines))
    connection.commit()


def record_initial_parse(
    connection: sqlite3.Connection, receipt_id: str, parsed: dict[str, Any]
) -> None:
    """Store the first parser output before rules or human review enrich it.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current OCR or review transaction.
    receipt_id : str
        Receipt whose parse was recorded.
    parsed : dict[str, Any]
        Unmodified parser output for the OCR attempt.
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
    receipt_image: str,
    groceries_image: str | None,
    tracker_id: str = DEFAULT_TRACKER,
) -> str:
    """Create an uploaded receipt awaiting extraction.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_image : str
        Relative original receipt image path.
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
    connection.execute(
        "INSERT INTO receipts (id, status, receipt_image, groceries_image, tracker_id) "
        "VALUES (?, 'uploaded', ?, ?, ?)",
        (receipt_id, receipt_image, groceries_image, tracker_id),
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
    connection: sqlite3.Connection, tracker_id: str = DEFAULT_TRACKER
) -> list[dict[str, Any]]:
    """Read confirmed purchases and lines for local analytics views.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.

    tracker_id : str
        Tracker whose data is being read or written.

    Returns
    -------
    list[dict[str, Any]]
        Confirmed purchases with their saved item lines.
    """
    purchases = connection.execute(
        "SELECT id, merchant, purchased_at, city, state, total_cents "
        "FROM receipts WHERE status = 'confirmed' AND deleted_at IS NULL "
        "AND tracker_id = ? ORDER BY purchased_at DESC, id DESC",
        (tracker_id,),
    ).fetchall()
    result = []
    for purchase in purchases:
        row = dict(purchase)
        row["items"] = [
            dict(item)
            for item in connection.execute(
                "SELECT id, raw_name, name, category, quantity, unit, price_cents, item_code "
                "FROM items WHERE receipt_id = ? ORDER BY position",
                (row["id"],),
            )
        ]
        for item in row["items"]:
            item["comparison_quantity"], item["comparison_unit"] = comparison_amount(
                item["quantity"], item["unit"]
            )
        result.append(row)
    return result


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
        for item_id in dict.fromkeys(ids):
            updated = connection.execute(
                f"UPDATE items SET {field} = ? WHERE id = ? "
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
            remember = (
                _remember_item_name if field == "name" else _remember_item_category
            )
            remember(
                connection,
                tracker_id,
                item["merchant"],
                item["raw_name"],
                item["item_code"],
                value,
            )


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
        suggestions = parse_lines(result["ocr"]["lines"])
        archived = set(list_archived_categories(connection, result["tracker_id"]))
        for item in suggestions["items"]:
            merchant = suggestions["merchant"]
            remembered_name = name_for_item(
                connection,
                merchant,
                item["item_code"],
                item["raw_name"],
                result["tracker_id"],
            )
            rule = match_rule(
                connection,
                merchant,
                item["raw_name"],
                item["item_code"],
                result["tracker_id"],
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
                result["tracker_id"],
            )
            if remembered:
                item["category"] = remembered
            if item.get("category") in archived:
                item["category"] = "Uncategorized"
        result["suggestions"] = suggestions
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
    keys = []
    if item_code:
        keys.append(f"code:{item_code}")
    if raw_name.strip():
        keys.append(f"text:{raw_name.strip().casefold()}")
    for key in keys:
        row = connection.execute(
            "SELECT category FROM item_categories WHERE tracker_id = ? "
            "AND merchant = ? AND item_key = ?",
            (tracker_id, merchant.strip().casefold(), key),
        ).fetchone()
        if row:
            return str(row["category"])
    store_name = _category_store_key(merchant)
    printed_name = " ".join(raw_name.casefold().split())
    if not store_name or not (printed_name or item_code):
        return None
    by_code: set[str] = set()
    by_text: set[str] = set()
    for row in connection.execute(
        "SELECT r.merchant, i.item_code, i.raw_name, i.category FROM items i "
        "JOIN receipts r ON r.id = i.receipt_id "
        "WHERE r.tracker_id = ? AND r.status = 'confirmed' AND r.deleted_at IS NULL "
        "AND ((? != '' AND i.item_code = ?) "
        "OR (? != '' AND replace(lower(i.raw_name), ' ', '') = ?))",
        (tracker_id, item_code, item_code, printed_name, printed_name.replace(" ", "")),
    ):
        if _category_store_key(row["merchant"]) != store_name:
            continue
        saved_code = row["item_code"]
        if item_code and saved_code:
            if item_code == saved_code:
                by_code.add(row["category"])
        elif printed_name == " ".join(row["raw_name"].casefold().split()):
            by_text.add(row["category"])
    categories = by_code or by_text
    if len(categories) == 1 and "Uncategorized" not in categories:
        return categories.pop()
    return None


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
            "ON r.id = i.receipt_id WHERE r.tracker_id = ? "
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
            "ON r.id = i.receipt_id WHERE r.tracker_id = ? GROUP BY i.category",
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
    for item in items:
        if not isinstance(item, dict):
            raise TypeError("Each item must be an object")
        price = item.get("price_cents", 0)
        if not isinstance(price, int) or price < 0:
            raise ValueError("Item price must be nonnegative cents")
        name = str(item.get("name", "")).strip()
        if not name:
            raise ValueError("Each item needs a name")
        item_code = str(item.get("item_code", ""))[:14]
        if item_code and (
            not item_code.isdigit() or len(item_code) not in {4, 10, 11, 12, 13, 14}
        ):
            raise ValueError("Item codes must contain 4 or 10 to 14 digits")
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
        if (
            receipt["status"] != "confirmed"
            and receipt["ocr"]
            and receipt["ocr"]["status"] == "completed"
        ):
            record_initial_parse(
                connection, receipt_id, parse_lines(receipt["ocr"]["lines"])
            )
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
                "name, category, quantity, unit, price_cents) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), receipt_id, position, *item),
            )
            raw_name, item_code, _, category, _, _, _ = item
            if remembered_items[position]:
                _remember_item_name(
                    connection, tracker_id, merchant, raw_name, item_code, item[2]
                )
            _remember_item_category(
                connection, tracker_id, merchant, raw_name, item_code, category
            )
    return True


def _remember_item_name(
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


def _remember_item_category(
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
    item_key = (
        f"code:{item_code}" if item_code else f"text:{raw_name.strip().casefold()}"
    )
    if category == "Uncategorized":
        connection.execute(
            "DELETE FROM item_categories WHERE tracker_id = ? "
            "AND merchant = ? AND item_key = ?",
            (tracker_id, merchant.strip().casefold(), item_key),
        )
    else:
        connection.execute(
            "INSERT INTO item_categories VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tracker_id, merchant, item_key) DO UPDATE SET category=excluded.category",
            (tracker_id, merchant.strip().casefold(), item_key, category),
        )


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
        "ON r.id = i.receipt_id WHERE r.tracker_id = ?",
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
