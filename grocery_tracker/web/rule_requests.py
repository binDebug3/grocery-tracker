"""Serve item rule creation and updates."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any

from grocery_tracker.data import item_rules, store

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler


def edit_rule(
    handler: GroceryHandler,
    connection: sqlite3.Connection,
    tracker_id: str,
    payload: dict[str, Any],
) -> None:
    """Update an explicit or learned rule.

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
    with connection:
        changed = item_rules.change_rule(connection, tracker_id, payload)
    handler.send_json(
        HTTPStatus.OK if changed else HTTPStatus.NOT_FOUND,
        {"status": "saved"} if changed else {"error": "Rule is unavailable"},
    )


def create_rule(
    handler: GroceryHandler,
    data_dir: Path,
    tracker_id: str,
    payload: dict[str, Any],
) -> None:
    """Create an explicit item rule.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Directory containing grocery data.
    tracker_id : str
        Authorized tracker scope.
    payload : dict[str, Any]
        Submitted request fields.
    """
    with closing(store.connect(data_dir)) as connection, connection:
        rule_id = item_rules.create_rule(connection, payload, tracker_id)
    handler.send_json(HTTPStatus.CREATED, {"id": rule_id})
