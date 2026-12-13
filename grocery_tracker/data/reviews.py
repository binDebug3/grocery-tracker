"""Save review drafts and confirmed receipt corrections."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Mapping
from typing import Any, Literal, TypedDict

from grocery_tracker.data.item_rules import remember_item_category, remember_item_name
from grocery_tracker.data.receipt_records import get_receipt, record_initial_parse


class ReviewConflict(Exception):
    """Signal that a receipt changed after the editor loaded it."""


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


class ReviewItem(TypedDict):
    """Represent validated item fields in the saved review."""

    raw_name: str
    item_code: str
    name: str
    category: str
    quantity: str
    unit: str
    price_cents: int
    kind: Literal["purchase", "discount"]
    excluded_from_spending: bool


class ValidatedReview(TypedDict):
    """Represent receipt fields and items ready to persist."""

    merchant: str
    purchased_at: str
    street: str
    city: str
    state: str
    zip_code: str
    tax_cents: int | None
    total_cents: int | None
    items: list[ReviewItem]


def _review_item(
    item: object, code_lengths: set[int], costco: bool
) -> tuple[ReviewItem, bool]:
    """Validate one item and determine whether its name should be learned.

    Parameters
    ----------
    item : object
        Submitted line item.
    code_lengths : set[int]
        Permitted printed code lengths for this merchant.
    costco : bool
        Whether the merchant accepts Costco’s short codes.

    Returns
    -------
    tuple[ReviewItem, bool]
        Item fields and the name learning flag.
    """
    if not isinstance(item, dict):
        raise TypeError("Each item must be an object")
    kind = item.get("kind", "purchase")
    if kind not in ("purchase", "discount"):
        raise ValueError("Invalid line item kind")
    price = item.get("price_cents", 0)
    discount = kind == "discount"
    if type(price) is not int or (price >= 0 if discount else price < 0):
        if discount:
            raise ValueError("Discount price must be negative cents")
        raise ValueError("Item price must be nonnegative cents")
    name = str(item.get("name", "")).strip()
    if not name:
        raise ValueError("Each item needs a name")
    if discount:
        return {
            "raw_name": name[:200],
            "item_code": "",
            "name": name[:200],
            "category": "",
            "quantity": "",
            "unit": "",
            "price_cents": price,
            "kind": "discount",
            "excluded_from_spending": item.get("excluded_from_spending") is True,
        }, False
    item_code = str(item.get("item_code", ""))[:14]
    if item_code and (not item_code.isdigit() or len(item_code) not in code_lengths):
        lengths = "4 to 7 or 10 to 14" if costco else "4 or 10 to 14"
        raise ValueError(f"Item codes must contain {lengths} digits")
    category = str(item.get("category", "Uncategorized")).strip()[:80]
    if not category:
        raise ValueError("Each item needs a category")
    raw_name = str(item.get("raw_name", name))
    return {
        "raw_name": raw_name[:200],
        "item_code": item_code,
        "name": name[:200],
        "category": category,
        "quantity": str(item.get("quantity", "1"))[:30],
        "unit": str(item.get("unit", "each"))[:30],
        "price_cents": price,
        "kind": "purchase",
        "excluded_from_spending": item.get("excluded_from_spending") is True,
    }, item.get("remember_name") is True and name != raw_name.strip()


def _validate_review(
    payload: Mapping[str, object],
) -> tuple[ValidatedReview, list[bool]]:
    """Normalize receipt fields and items before writing a review.

    Parameters
    ----------
    payload : Mapping[str, object]
        Submitted receipt fields and line items.

    Returns
    -------
    tuple[ValidatedReview, list[bool]]
        Validated purchase and per-item name learning flags.
    """
    items = payload.get("items", [])
    if not isinstance(items, list) or len(items) > 300:
        raise ValueError("Items must be a list of at most 300 entries")
    total = payload.get("total_cents")
    if total is not None and (not isinstance(total, int) or total < 0):
        raise ValueError("Total must be a nonnegative number of cents")
    tax = payload.get("tax_cents")
    if tax is not None and (not isinstance(tax, int) or tax < 0):
        raise ValueError("Tax must be a nonnegative number of cents")
    merchant = str(payload.get("merchant", ""))[:200]
    costco = merchant.strip().casefold() in {"costco", "costco wholesale"}
    code_lengths = {4, 10, 11, 12, 13, 14}
    if costco:
        code_lengths.update({5, 6, 7})
    clean_items = []
    remembered_items = []
    for item in items:
        validated, remember = _review_item(item, code_lengths, costco)
        clean_items.append(validated)
        remembered_items.append(remember)
    return {
        "merchant": merchant,
        "purchased_at": str(payload.get("purchased_at", ""))[:40],
        "street": str(payload.get("street", ""))[:200],
        "city": str(payload.get("city", ""))[:100],
        "state": str(payload.get("state", ""))[:40],
        "zip_code": str(payload.get("zip_code", ""))[:20],
        "tax_cents": tax,
        "total_cents": total,
        "items": clean_items,
    }, remembered_items


def save_review(
    connection: sqlite3.Connection,
    receipt_id: str,
    payload: Mapping[str, object],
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
    payload : Mapping[str, object]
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
    reviewed, remembered_items = _validate_review(payload)
    merchant = reviewed["merchant"]
    tracker_id = receipt["tracker_id"]
    with connection:
        updated = connection.execute(
            "UPDATE receipts SET merchant=?, purchased_at=?, street=?, city=?, "
            "state=?, zip_code=?, tax_cents=?, total_cents=?, "
            "status='confirmed', revision=revision+1 "
            "WHERE id=? AND tracker_id=? AND revision=? AND deleted_at IS NULL",
            (
                merchant,
                reviewed["purchased_at"],
                reviewed["street"],
                reviewed["city"],
                reviewed["state"],
                reviewed["zip_code"],
                reviewed["tax_cents"],
                reviewed["total_cents"],
                receipt_id,
                tracker_id,
                revision,
            ),
        )
        if updated.rowcount != 1:
            raise ReviewConflict(conflict)
        if receipt["status"] != "confirmed" and receipt["suggestions"] is not None:
            record_initial_parse(connection, receipt_id, receipt["suggestions"])
        connection.execute(
            "INSERT INTO receipt_parse_comparisons (receipt_id, "
            "final_review_json, reviewed_at) "
            "VALUES (?, ?, CURRENT_TIMESTAMP) ON CONFLICT(receipt_id) DO UPDATE SET "
            "final_review_json = excluded.final_review_json, reviewed_at = "
            "excluded.reviewed_at",
            (receipt_id, json.dumps(reviewed, ensure_ascii=False)),
        )
        connection.execute(
            "DELETE FROM review_drafts WHERE receipt_id = ?", (receipt_id,)
        )
        connection.execute("DELETE FROM items WHERE receipt_id=?", (receipt_id,))
        for position, item in enumerate(reviewed["items"]):
            connection.execute(
                "INSERT INTO items (id, receipt_id, position, raw_name, item_code, "
                "name, category, quantity, unit, price_cents, kind, "
                "excluded_from_spending) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    str(uuid.uuid4()),
                    receipt_id,
                    position,
                    item["raw_name"],
                    item["item_code"],
                    item["name"],
                    item["category"],
                    item["quantity"],
                    item["unit"],
                    item["price_cents"],
                    item["kind"],
                    item["excluded_from_spending"],
                ),
            )
            if item["kind"] == "discount":
                continue
            if remembered_items[position]:
                remember_item_name(
                    connection,
                    tracker_id,
                    merchant,
                    item["raw_name"],
                    item["item_code"],
                    item["name"],
                )
            remember_item_category(
                connection,
                tracker_id,
                merchant,
                item["raw_name"],
                item["item_code"],
                item["category"],
            )
    return True


def update_spending_exclusions(
    connection: sqlite3.Connection,
    receipt_id: str,
    tracker_id: str,
    revision: int,
    changes: dict[str, bool],
) -> int:
    """Update saved exclusions while preserving item IDs and receipt evidence.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    receipt_id : str
        Confirmed receipt to update.
    tracker_id : str
        Authorized tracker.
    revision : int
        Version loaded by the editor.
    changes : dict[str, bool]
        Item IDs and their new exclusion states.

    Returns
    -------
    int
        New receipt revision.
    """
    with connection:
        updated: sqlite3.Cursor = connection.execute(
            "UPDATE receipts SET revision = revision + 1 "
            "WHERE id = ? AND tracker_id = ? AND revision = ? "
            "AND status = 'confirmed' AND deleted_at IS NULL",
            (receipt_id, tracker_id, revision),
        )
        if updated.rowcount != 1:
            raise ReviewConflict("This receipt changed. Reopen it before saving.")
        changed: sqlite3.Cursor = connection.executemany(
            "UPDATE items SET excluded_from_spending = ? "
            "WHERE receipt_id = ? AND id = ?",
            [(excluded, receipt_id, item_id) for item_id, excluded in changes.items()],
        )
        if changed.rowcount != len(changes):
            raise ReviewConflict(
                "These items changed. Reopen the receipt before saving."
            )
    return revision + 1
