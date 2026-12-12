"""Manage tracker membership and identify authenticated grocery users."""

from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from typing import Any

INVITE_LIFETIME = 7 * 24 * 60 * 60


@dataclass(frozen=True)
class Account:
    """Identity and permissions supplied by the authenticated proxy."""

    user_id: str
    email: str
    admin: bool
    display_name: str = ""


def membership(
    connection: sqlite3.Connection, account: Account, tracker_id: str
) -> sqlite3.Row | None:
    """Return the tracker and the caller's effective role.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    account : Account
        Signed-in account.
    tracker_id : str
        Tracker identifier.

    Returns
    -------
    sqlite3.Row or None
        Tracker row with its role, if accessible.
    """
    row: sqlite3.Row | None = connection.execute(
        "SELECT t.id, t.name, CASE WHEN ? THEN 'admin' ELSE m.role END AS role "
        "FROM trackers t LEFT JOIN tracker_members m "
        "ON t.id = m.tracker_id AND m.user_id = ? "
        "WHERE t.id = ? AND (? OR m.role IS NOT NULL)",
        (account.admin, account.user_id, tracker_id, account.admin),
    ).fetchone()
    return row


def list_trackers(
    connection: sqlite3.Connection, account: Account
) -> list[dict[str, Any]]:
    """List trackers visible to the signed-in account.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    account : Account
        Signed-in account.

    Returns
    -------
    list[dict[str, Any]]
        Accessible tracker identifiers, names, and roles.
    """
    return [
        dict(row)
        for row in connection.execute(
            "SELECT t.id, t.name, CASE WHEN ? THEN 'admin' ELSE m.role END AS role "
            "FROM trackers t LEFT JOIN tracker_members m "
            "ON t.id = m.tracker_id AND m.user_id = ? "
            "WHERE ? OR m.role IS NOT NULL ORDER BY t.name COLLATE NOCASE, t.id",
            (account.admin, account.user_id, account.admin),
        )
    ]


def create_tracker(connection: sqlite3.Connection, account: Account, name: str) -> str:
    """Create a tracker and its owner in the same transaction.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    account : Account
        Signed-in account.
    name : str
        Display name for the new tracker.

    Returns
    -------
    str
        Identifier of the new tracker.
    """
    tracker_id = uuid.uuid4().hex
    connection.execute("INSERT INTO trackers VALUES (?, ?)", (tracker_id, name))
    connection.execute(
        "INSERT INTO tracker_members (tracker_id, user_id, email, role) "
        "VALUES (?, ?, ?, 'owner')",
        (tracker_id, account.user_id, account.email),
    )
    return tracker_id


def issue_invite(connection: sqlite3.Connection, tracker_id: str, email: str) -> str:
    """Store a one-time invitation and return its secret.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    tracker_id : str
        Tracker identifier.
    email : str
        Invited account email address.

    Returns
    -------
    str
        Invitation token for the recipient.
    """
    token = secrets.token_urlsafe(32)
    connection.execute(
        "INSERT INTO tracker_invites VALUES (?, ?, ?, ?)",
        (
            hashlib.sha256(token.encode()).hexdigest(),
            tracker_id,
            email,
            int(time.time()) + INVITE_LIFETIME,
        ),
    )
    return token


def accept_invite(
    connection: sqlite3.Connection, account: Account, token: str
) -> str | None:
    """Consume a valid invite and grant membership atomically.

    Parameters
    ----------
    connection : sqlite3.Connection
        Open grocery database.
    account : Account
        Signed-in account.
    token : str
        Invitation token presented by the account.

    Returns
    -------
    str or None
        Tracker identifier if the invitation was accepted.
    """
    invitation = connection.execute(
        "DELETE FROM tracker_invites WHERE token_hash = ? AND email = ? "
        "AND expires_at > ? RETURNING tracker_id",
        (hashlib.sha256(token.encode()).hexdigest(), account.email, int(time.time())),
    ).fetchone()
    if invitation is None:
        return None
    tracker_id = str(invitation["tracker_id"])
    connection.execute(
        "INSERT INTO tracker_members (tracker_id, user_id, email, role) "
        "VALUES (?, ?, ?, 'member') ON CONFLICT (tracker_id, user_id) "
        "DO UPDATE SET email = excluded.email",
        (tracker_id, account.user_id, account.email),
    )
    return tracker_id
