"""Serve Grocery's tracker-scoped receipt and merge AI requests."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError

import item_rules
import receipt_ai
import store

if TYPE_CHECKING:
    from app import GroceryHandler


def ai_preferences(
    connection: sqlite3.Connection, tracker_id: str
) -> tuple[bool, bool]:
    """Return opt-in and preview preferences for the selected tracker.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Authorized tracker.

    Returns
    -------
    tuple[bool, bool]
        Enabled and preview values, using opt-in defaults.
    """
    row = connection.execute(
        "SELECT enabled, preview FROM tracker_ai_settings WHERE tracker_id = ?",
        (tracker_id,),
    ).fetchone()
    return (bool(row["enabled"]), bool(row["preview"])) if row else (False, True)


def review_with_ai(
    handler: GroceryHandler, data_dir: Path, receipt_id: str, payload: dict[str, Any]
) -> None:
    """Preview or run an evidence-linked check of an authorized receipt.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Directory containing the grocery database.
    receipt_id : str
        Target receipt.
    payload : dict[str, Any]
        Preview fingerprint supplied after user approval, if required.
    """
    with closing(store.connect(data_dir)) as connection:
        tracker_id = handler.tracker_access(connection, "", receipt_id)
        if tracker_id is None:
            return
        enabled, preview = ai_preferences(connection, tracker_id)
        configured = receipt_ai.provider()
        if not enabled or configured is None:
            handler.send_json(HTTPStatus.OK, {"status": "skipped"})
            return
        receipt = store.get_receipt(connection, receipt_id)
        categories = item_rules.list_categories(connection, tracker_id)
    if receipt is None:
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Receipt not found"})
        return
    send_ai_suggestions(
        handler,
        configured[0],
        payload,
        preview,
        receipt_ai.prepare_check(receipt, configured[1], categories),
        receipt_ai.read_suggestions,
    )


def suggest_merges_with_ai(
    handler: GroceryHandler, data_dir: Path, path: str, payload: dict[str, Any]
) -> None:
    """Review shortlisted item pairs for one authorized tracker.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    data_dir : Path
        Directory containing the grocery database.
    path : str
        Merge suggestion endpoint path.
    payload : dict[str, Any]
        Known result revision or fingerprint for an approved preview.
    """
    with closing(store.connect(data_dir)) as connection:
        tracker_id = handler.tracker_access(connection, path)
        if tracker_id is None:
            return
        enabled, preview = ai_preferences(connection, tracker_id)
        configured = receipt_ai.provider()
        if not enabled or configured is None:
            handler.send_json(HTTPStatus.OK, {"status": "skipped"})
            return
        purchases = store.list_insight_purchases(connection, tracker_id)
    url, model = configured
    send_ai_suggestions(
        handler,
        url,
        payload,
        preview,
        receipt_ai.prepare_merges(purchases, model),
        receipt_ai.read_merge_suggestions,
    )


def send_ai_suggestions(
    handler: GroceryHandler,
    url: str,
    payload: dict[str, Any],
    preview: bool,
    check: dict[str, Any] | None,
    read_result: Callable[[str, dict[str, Any]], list[dict[str, Any]]],
) -> None:
    """Apply preview and result validation to one provider request.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    url : str
        Configured provider URL.
    payload : dict[str, Any]
        Optional approval and already reviewed revision.
    preview : bool
        Whether the tracker requires preview approval.
    check : dict[str, Any] or None
        Prepared provider body and trusted local context.
    read_result : callable
        Validator for the task-specific response.
    """
    if check is None:
        handler.send_json(HTTPStatus.OK, {"status": "skipped"})
        return
    body = check["body"]
    fingerprint = receipt_ai.check_fingerprint(url, body)
    approved = payload.get("approval")
    if payload.get("known") == fingerprint:
        handler.send_json(HTTPStatus.OK, {"status": "unchanged"})
        return
    if (preview or approved is not None) and approved != fingerprint:
        handler.send_json(
            HTTPStatus.OK,
            {
                "status": "preview",
                "destination": url,
                "body": body,
                "approval": fingerprint,
            },
        )
        return
    try:
        suggestions = read_result(receipt_ai.chat(url, body), check)
    except (OSError, TimeoutError, ValueError, TypeError, KeyError, IndexError):
        handler.send_json(HTTPStatus.OK, {"status": "unavailable"})
        return
    handler.send_json(
        HTTPStatus.OK,
        {"status": "checked", "suggestions": suggestions, "revision": fingerprint},
    )


def test_ai_provider(handler: GroceryHandler, connection: sqlite3.Connection) -> None:
    """Check whether the configured model returns usable text.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    connection : sqlite3.Connection
        Tracker transaction to release before making the provider request.
    """
    configured = receipt_ai.provider()
    if configured is None:
        raise ValueError("The server operator must configure an AI provider first")
    connection.rollback()
    try:
        response = receipt_ai.chat(
            configured[0],
            {
                "model": configured[1],
                "messages": [{"role": "user", "content": "Reply with the word ready."}],
                "max_tokens": 128,
                **receipt_ai.reasoning_options(configured[1]),
            },
        )
        if not response.strip():
            raise ValueError("Provider returned empty text")
    except HTTPError as exc:
        error = f"The AI provider returned HTTP {exc.code}. Check the provider configuration."
    except OSError as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        if isinstance(reason, TimeoutError):
            error = (
                "The AI model timed out. If it is still loading, try again "
                "once it is ready."
            )
        else:
            error = "Grocery could not connect to the AI provider. Check its address and network."
    except (ValueError, TypeError, KeyError, IndexError):
        error = "The AI provider did not return a usable answer. Check the configured model."
    else:
        handler.send_json(HTTPStatus.OK, {"status": "ready"})
        return
    handler.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": error})
