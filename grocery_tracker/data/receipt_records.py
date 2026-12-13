"""Persist receipt records, original images, and OCR results."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import sqlite3
import uuid
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from grocery_tracker.data.schema import DEFAULT_TRACKER
from grocery_tracker.receipts.receipt_parser import (
    PARSER_VERSION,
)
from grocery_tracker.receipts.receipt_suggestions import build_receipt_suggestions
from grocery_tracker.receipts.receipt_types import ReceiptEvidence

MAX_IMAGE_BYTES = 15 * 1024 * 1024


def save_ocr_result(
    connection: sqlite3.Connection,
    receipt_id: str,
    engine: str,
    engine_version: str,
    lines: ReceiptEvidence,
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
    lines : ReceiptEvidence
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
    connection: sqlite3.Connection, receipt_id: str, parsed: Mapping[str, object]
) -> None:
    """Store the first automatic suggestions before human review.

    Parameters
    ----------
    connection : sqlite3.Connection
        Current OCR or review transaction.
    receipt_id : str
        Receipt whose parse was recorded.
    parsed : Mapping[str, object]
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
        "AND deleted_at IS NULL ORDER BY status = 'confirmed' DESC, "
        "uploaded_at, id LIMIT 1",
        (tracker_id, receipt_image),
    ).fetchone()
    return str(row["id"]) if row else None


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
        "d.updated_at AS draft_updated_at, "
        "(EXISTS (SELECT 1 FROM items i WHERE i.receipt_id = r.id "
        "AND i.excluded_from_spending = 1) OR EXISTS ("
        "SELECT 1 FROM json_each(d.payload_json, '$.items') "
        "WHERE json_extract(CASE WHEN type = 'object' THEN value END, "
        "'$.excluded_from_spending') = 1"
        ")) AS has_excluded_items FROM receipts r "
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
