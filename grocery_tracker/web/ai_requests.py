"""Serve Grocery's tracker-scoped receipt and merge AI requests."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from http import HTTPStatus
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError, URLError

from grocery_tracker.data import item_rules, store
from grocery_tracker.receipts import receipt_ai

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler

# Serialize overlapping checks without holding a SQLite write transaction
# during the provider call. The HTTP service runs in a single process.
MERGE_CHECK_LOCKS = tuple(Lock() for _ in range(64))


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
        lock = MERGE_CHECK_LOCKS[hash(tracker_id) % len(MERGE_CHECK_LOCKS)]
        with lock:
            enabled, preview = ai_preferences(connection, tracker_id)
            configured = receipt_ai.provider()
            if not enabled or configured is None:
                handler.send_json(HTTPStatus.OK, {"status": "skipped"})
                return
            url, model = configured
            purchases = store.list_insight_purchases(connection, tracker_id)
            send_ai_suggestions(
                handler,
                url,
                payload,
                preview,
                receipt_ai.prepare_merges(purchases, model),
                receipt_ai.read_merge_suggestions,
                merge_cache=(connection, tracker_id),
            )


def send_ai_suggestions(
    handler: GroceryHandler,
    url: str,
    payload: dict[str, Any],
    preview: bool,
    check: dict[str, Any] | None,
    read_result: Callable[[str, dict[str, Any]], list[dict[str, Any]]],
    *,
    merge_cache: tuple[sqlite3.Connection, str] | None = None,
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
    merge_cache : tuple[sqlite3.Connection, str] or None
        Open database and authorized tracker for reusable merge results.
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
    if merge_cache is not None:
        connection, tracker_id = merge_cache
        cached = connection.execute(
            "SELECT suggestions_json FROM tracker_merge_checks "
            "WHERE tracker_id = ? AND revision = ?",
            (tracker_id, fingerprint),
        ).fetchone()
        if cached is not None:
            handler.send_json(
                HTTPStatus.OK,
                {
                    "status": "checked",
                    "revision": fingerprint,
                    "suggestions": json.loads(cached["suggestions_json"]),
                },
            )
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
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        message = ai_failure_message(exc)
        handler.log_error("AI check unavailable: %s", message)
        handler.send_json(HTTPStatus.OK, {"status": "unavailable", "message": message})
        return
    if merge_cache is not None:
        connection, tracker_id = merge_cache
        with connection:
            connection.execute(
                "INSERT INTO tracker_merge_checks "
                "(tracker_id, revision, suggestions_json) VALUES (?, ?, ?) "
                "ON CONFLICT(tracker_id) DO UPDATE SET revision = excluded.revision, "
                "suggestions_json = excluded.suggestions_json",
                (tracker_id, fingerprint, json.dumps(suggestions, ensure_ascii=False)),
            )
    handler.send_json(
        HTTPStatus.OK,
        {"status": "checked", "suggestions": suggestions, "revision": fingerprint},
    )


def ai_failure_message(error: Exception) -> str:
    """Describe a provider failure without exposing provider response data.

    Parameters
    ----------
    error : Exception
        Transport or response validation failure.

    Returns
    -------
    str
        Safe explanation for the reviewer and the server log.
    """
    if isinstance(error, HTTPError):
        return (
            f"The AI provider returned HTTP {error.code}. "
            "Check the provider configuration."
        )
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, TimeoutError):
        return "The AI model timed out. Try again when the model is ready."
    if isinstance(error, OSError):
        return (
            "Grocery could not connect to the AI provider. "
            "Check its address and network."
        )
    return "The AI provider did not return a usable answer. Check the configured model."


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
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        error = ai_failure_message(exc)
    else:
        handler.send_json(HTTPStatus.OK, {"status": "ready"})
        return
    handler.send_json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": error})
