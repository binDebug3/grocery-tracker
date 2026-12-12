"""Serve purchase history and price comparison updates."""

from __future__ import annotations

import json
import sqlite3
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from grocery_tracker.data import store

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler


def save_price_details(
    handler: GroceryHandler,
    connection: sqlite3.Connection,
    tracker_id: str,
    payload: dict[str, Any],
) -> None:
    """Validate and save price comparison metadata.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    connection : sqlite3.Connection
        Open tracker database.
    tracker_id : str
        Authorized tracker scope.
    payload : dict[str, Any]
        Submitted request fields.
    """
    item_id = str(payload.get("item_id", ""))
    available = connection.execute(
        "SELECT items.id FROM items JOIN receipts ON "
        "receipts.id = items.receipt_id WHERE items.id = ? "
        "AND receipts.tracker_id = ? AND receipts.deleted_at IS NULL",
        (item_id, tracker_id),
    ).fetchone()
    if available is None:
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Item unavailable"})
        return
    details = payload.get("details", {})
    if not isinstance(details, dict):
        raise ValueError("Details must be an object")  # noqa: TRY004
    allowed = {"variant", "quantity", "unit", "county", "confirmed"}
    if set(details) - allowed or any(
        not isinstance(value, (str, bool)) or len(str(value)) > 300
        for value in details.values()
    ):
        raise ValueError("Invalid comparison details")
    if details.get("confirmed") is True:
        quantity = float(str(details.get("quantity", "0")))
        if not 0 < quantity < 1_000_000:
            raise ValueError("Quantity must be positive and finite")
        if not all(str(details.get(key, "")).strip() for key in ("variant", "unit")):
            raise ValueError("Variant and unit are required")
    with connection:
        connection.execute(
            "INSERT INTO price_details VALUES (?, ?) ON "
            "CONFLICT(item_id) "
            "DO UPDATE SET details = excluded.details",
            (item_id, json.dumps(details)),
        )
    handler.send_json(HTTPStatus.OK, {"status": "saved"})


def edit_insight_items(
    handler: GroceryHandler,
    connection: sqlite3.Connection,
    tracker_id: str,
    payload: dict[str, Any],
) -> None:
    """Update selected items and return current history links.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    connection : sqlite3.Connection
        Open tracker database.
    tracker_id : str
        Authorized tracker scope.
    payload : dict[str, Any]
        Submitted request fields.
    """
    store.update_insight_items(connection, tracker_id, payload)
    handler.send_json(
        HTTPStatus.OK,
        {
            "status": "updated",
            "history_links": store.list_purchase_history_links(connection, tracker_id),
        },
    )
