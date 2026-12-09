"""Serve tracker administration, membership, and preferences."""

from __future__ import annotations

import sqlite3
from http import HTTPStatus
from typing import TYPE_CHECKING, Any

from grocery_tracker.data import item_rules
from grocery_tracker.receipts import receipt_ai
from grocery_tracker.web import accounts
from grocery_tracker.web.ai_requests import ai_preferences, test_ai_provider

if TYPE_CHECKING:
    from grocery_tracker.app import GroceryHandler


def manage_trackers(
    handler: GroceryHandler,
    connection: sqlite3.Connection,
    path: str,
    payload: dict[str, Any],
) -> None:
    """Serve tracker selection, administration, and invitations.

    Parameters
    ----------
    handler : GroceryHandler
        Current HTTP request and response writer.
    connection : sqlite3.Connection
        Open grocery database.
    path : str
        Requested tracker route.
    payload : dict[str, Any]
        Request values, empty for reads.
    """
    account = handler.account()
    if account is None:
        handler.send_json(HTTPStatus.UNAUTHORIZED, {"error": "Sign in required"})
        return
    if path == "/api/trackers" and handler.command == "GET":
        handler.send_json(
            HTTPStatus.OK,
            {
                "trackers": accounts.list_trackers(connection, account),
                "user_id": account.user_id,
            },
        )
        return
    if path == "/api/trackers/accept" and handler.command == "POST":
        tracker_id = accounts.accept_invite(
            connection, account, str(payload.get("token", ""))
        )
        if tracker_id:
            connection.commit()
            handler.send_json(HTTPStatus.OK, {"id": tracker_id})
        else:
            handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Invitation unavailable"})
        return
    if path == "/api/trackers" and handler.command == "POST":
        name = str(payload.get("name", "")).strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Enter a tracker name of up to 100 characters")
        tracker_id = accounts.create_tracker(connection, account, name)
        connection.commit()
        handler.send_json(HTTPStatus.CREATED, {"id": tracker_id})
        return
    segments = path.removeprefix("/api/trackers/").split("/")
    tracker_id = segments[0]
    if handler.command != "GET":
        connection.execute("BEGIN IMMEDIATE")
    tracker = accounts.membership(connection, account, tracker_id)
    if tracker is None or tracker["role"] not in {"owner", "admin"}:
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Tracker unavailable"})
        return
    action = segments[1] if len(segments) == 2 else ""
    if action == "ai-settings" and handler.command == "GET":
        enabled, preview = ai_preferences(connection, tracker_id)
        configured = receipt_ai.provider()
        handler.send_json(
            HTTPStatus.OK,
            {
                "enabled": enabled,
                "preview": preview,
                "provider": {"url": configured[0], "model": configured[1]}
                if configured
                else None,
            },
        )
        return
    if action == "category-counts" and handler.command == "GET":
        handler.send_json(
            HTTPStatus.OK, item_rules.category_item_counts(connection, tracker_id)
        )
        return
    if action == "access" and handler.command == "GET":
        members = connection.execute(
            "SELECT user_id, CASE WHEN user_id = ? THEN ? "
            "ELSE COALESCE(NULLIF(email, ''), 'Tracker member') END "
            "AS label, role "
            "FROM tracker_members WHERE tracker_id = ? ORDER BY role DESC, label",
            (account.user_id, account.display_name or account.email, tracker_id),
        )
        invites = connection.execute(
            "SELECT token_hash AS id, email FROM tracker_invites "
            "WHERE tracker_id = ? AND expires_at > unixepoch()",
            (tracker_id,),
        )
        handler.send_json(
            HTTPStatus.OK,
            {
                "members": [dict(row) for row in members],
                "invites": [dict(row) for row in invites],
            },
        )
        return
    if handler.command != "POST":
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown tracker action"})
        return
    result: dict[str, Any] = {"id": tracker_id}
    if action == "rename":
        name = str(payload.get("name", "")).strip()
        if not 1 <= len(name) <= 100:
            raise ValueError("Enter a tracker name of up to 100 characters")
        connection.execute(
            "UPDATE trackers SET name = ? WHERE id = ?", (name, tracker_id)
        )
    elif action == "ai-settings":
        new_enabled, new_preview = payload.get("enabled"), payload.get("preview")
        if type(new_enabled) is not bool or type(new_preview) is not bool:
            raise ValueError("Choose whether to enable AI and preview requests")
        if new_enabled and receipt_ai.provider() is None:
            raise ValueError("The server operator must configure an AI provider first")
        connection.execute(
            "INSERT INTO tracker_ai_settings VALUES (?, ?, ?) "
            "ON CONFLICT(tracker_id) DO UPDATE SET enabled=excluded.enabled, preview=excluded.preview",
            (tracker_id, new_enabled, new_preview),
        )
    elif action == "test-ai":
        test_ai_provider(handler, connection)
        return
    elif action in {"archive-category", "restore-category"}:
        count = payload.get("expected_count")
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError("Enter a valid item count")
        item_rules.set_category_archived(
            connection,
            tracker_id,
            str(payload.get("name", "")).strip(),
            action == "archive-category",
            count,
        )
    elif action == "invite":
        email = str(payload.get("email", "")).strip().casefold()
        if "@" not in email or len(email) > 254:
            raise ValueError("Enter the recipient's Authentik email")
        result["token"] = accounts.issue_invite(connection, tracker_id, email)
    elif action == "revoke-invite":
        connection.execute(
            "DELETE FROM tracker_invites WHERE tracker_id = ? AND token_hash = ?",
            (tracker_id, str(payload.get("id", ""))),
        )
    elif action == "remove-member":
        connection.execute(
            "DELETE FROM tracker_members WHERE tracker_id = ? "
            "AND user_id = ? AND role = 'member'",
            (tracker_id, str(payload.get("id", ""))),
        )
    else:
        handler.send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown tracker action"})
        return
    connection.commit()
    handler.send_json(HTTPStatus.OK, result)
