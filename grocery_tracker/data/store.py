"""Persist grocery receipts, images, corrections, and reusable rules."""

from __future__ import annotations

import json
from typing import Any

from grocery_tracker.data import schema
from grocery_tracker.data.purchase_history import (
    POUNDS_PER_UNIT,
    change_purchase_history_links,
    comparison_amount,
    list_insight_purchases,
    list_purchase_history_links,
    move_purchase_history_links,
    purchase_history_item_ids,
    receipt_comparisons,
    update_insight_items,
)
from grocery_tracker.data.receipt_duplicates import (
    duplicate_receipts,
    keep_duplicate_receipts,
)
from grocery_tracker.data.receipt_records import (
    MAX_IMAGE_BYTES,
    create_receipt,
    find_receipt_photo,
    get_receipt,
    list_receipts,
    list_uploaded_receipt_ids,
    record_initial_parse,
    save_image,
    save_ocr_result,
    search_receipt_lines,
    set_catalog_status,
    set_receipt_trashed,
    suggest_receipt_addresses,
)
from grocery_tracker.data.reviews import (
    ReviewConflict,
    save_review,
    save_review_draft,
)

__all__ = [
    "DEFAULT_TRACKER",
    "MAX_IMAGE_BYTES",
    "POUNDS_PER_UNIT",
    "ReviewConflict",
    "change_purchase_history_links",
    "comparison_amount",
    "connect",
    "create_receipt",
    "duplicate_receipts",
    "find_receipt_photo",
    "get_receipt",
    "keep_duplicate_receipts",
    "list_insight_purchases",
    "list_purchase_history_links",
    "list_receipts",
    "list_uploaded_receipt_ids",
    "move_purchase_history_links",
    "purchase_history_item_ids",
    "receipt_comparisons",
    "record_initial_parse",
    "save_image",
    "save_ocr_result",
    "save_review",
    "save_review_draft",
    "search_receipt_lines",
    "set_catalog_status",
    "set_receipt_trashed",
    "suggest_receipt_addresses",
    "to_json",
    "update_insight_items",
]

connect = schema.connect
DEFAULT_TRACKER = schema.DEFAULT_TRACKER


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
