"""Verify tracker invitations and route isolation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from grocery_tracker.data import item_rules, store
from tests.tracker_ai_scenarios import check_ai_merge_access, check_receipt_ai_access
from tests.tracker_http import tracker_request


def test_tracker_invites_and_route_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker_receipt: str
) -> None:
    """Isolate signed-in accounts throughout a shared tracker’s lifecycle.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery database directory.
    monkeypatch : pytest.MonkeyPatch
        Fixture for the provider configuration.
    tracker_receipt : str
        Receipt created in the protected tracker.
    """
    receipt_path = f"/api/receipts/{tracker_receipt}?tracker=legacy"
    draft_path = f"/api/receipts/{tracker_receipt}/draft?tracker=legacy"
    photo_path = "/images/receipt.jpg?tracker=legacy"
    insights_path = "/api/insights?tracker=legacy"
    edit_path = "/api/insights/items?tracker=legacy"
    private = _invite_guest(receipt_path, photo_path)
    mock_chat = check_receipt_ai_access(
        tmp_path, monkeypatch, tracker_receipt, receipt_path, draft_path, private
    )
    updated, rename = _edit_confirmed_items(
        tmp_path, tracker_receipt, receipt_path, private, insights_path, edit_path
    )
    _archive_categories(insights_path, updated, private)
    _edit_rules(tmp_path, private)
    check_ai_merge_access(tmp_path, mock_chat, private, insights_path)
    _remove_guest(photo_path, draft_path, edit_path, rename)


def _invite_guest(receipt_path: str, photo_path: str) -> str:
    """Verify isolation, invite acceptance, and guest access.

    Parameters
    ----------
    receipt_path : str
        Resource path of the fixture receipt.
    photo_path : str
        Resource path of the protected photo.

    Returns
    -------
    str
        Scenario state used by subsequent assertions.
    """
    line_search = "/api/receipt-line-search?q=apple&tracker=legacy"
    history_links = "/api/insights/history-links?tracker=legacy"
    assert tracker_request("guest", "GET", line_search)[0] == 404
    assert tracker_request("guest", "POST", history_links, {})[0] == 404
    assert tracker_request("admin", "GET", line_search) == (200, b"[]")
    assert tracker_request("admin", "GET", history_links) == (200, b"{}")
    assert tracker_request("", "GET", receipt_path)[0] == 401
    assert tracker_request("guest", "GET", receipt_path)[0] == 404
    assert tracker_request("guest", "GET", photo_path)[0] == 404
    assert tracker_request("guest", "GET", "/api/trackers")[1].find(b"legacy") == -1
    status, data = tracker_request("admin", "GET", "/api/trackers/legacy/access")
    assert status == 200
    assert json.loads(data)["members"][0]["label"] == "admin@example.test"
    status, data = tracker_request(
        "guest", "POST", "/api/trackers", {"name": "Private"}
    )
    assert status == 201
    private = json.loads(data)["id"]
    assert tracker_request("guest", "GET", f"/api/rules?tracker={private}") == (
        200,
        b"[]",
    )
    assert tracker_request("admin", "GET", f"/api/receipts?tracker={private}")[0] == 200
    assert (
        tracker_request("guest", "GET", f"/api/categories?tracker={private}")[1].find(
            b"Secret group"
        )
        == -1
    )
    status, data = tracker_request(
        "admin",
        "POST",
        "/api/trackers/legacy/invite",
        {
            "email": "guest@example.test",
        },
    )
    assert status == 200
    token = json.loads(data)["token"]
    assert (
        tracker_request(
            "guest", "GET", receipt_path.replace("tracker=legacy", f"tracker={private}")
        )[0]
        == 404
    )
    assert (
        tracker_request("guest", "GET", f"/images/receipt.jpg?tracker={private}")[0]
        == 404
    )
    accept = "/api/trackers/accept"
    assert tracker_request("wrong", "POST", accept, {"token": token})[0] == 404
    assert tracker_request("guest", "POST", accept, {"token": token})[0] == 200
    assert tracker_request("guest", "POST", accept, {"token": token})[0] == 404
    assert tracker_request("guest", "GET", receipt_path)[0] == 200
    # Linked sign-in methods retain the broker's subject, even if its email changes.
    assert (
        tracker_request("guest", "GET", receipt_path, email="linked@example.test")[0]
        == 200
    )
    assert (
        tracker_request("unlinked", "GET", receipt_path, email="guest@example.test")[0]
        == 404
    )
    status, response = tracker_request(
        "admin", "GET", "/api/trackers", email="linked-admin@example.test"
    )
    assert status == 200
    assert {tracker["role"] for tracker in json.loads(response)["trackers"]} == {
        "admin"
    }
    assert (
        tracker_request("unlinked", "GET", receipt_path, email="admin@example.test")[0]
        == 404
    )
    assert tracker_request("guest", "GET", photo_path) == (200, b"receipt photo")
    return str(private)


def _edit_confirmed_items(
    tmp_path: Path,
    receipt: str,
    receipt_path: str,
    private: str,
    insights_path: str,
    edit_path: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Confirm a receipt and verify scoped item editing.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery database directory.
    receipt : str
        Receipt identifier.
    receipt_path : str
        Resource path of the fixture receipt.
    private : str
        Identifier of the guest’s separate tracker.
    insights_path : str
        Purchase insights resource path.
    edit_path : str
        Resource path for changing purchase items.

    Returns
    -------
    tuple[dict[str, Any], dict[str, Any]]
        Scenario state used by subsequent assertions.
    """
    with store.connect(tmp_path) as connection:
        pending = store.get_receipt(connection, receipt)
        assert (
            pending
            and pending["status"] == "needs_review"
            and pending["purchased_at"] == ""
        )
    purchase = {
        "revision": pending["revision"],
        "merchant": "Market",
        "total_cents": 385,
        "items": [
            {"name": "APPLES", "item_code": "4131", "price_cents": 185},
            {"name": "APPLES", "price_cents": 200},
        ],
    }
    malformed = f"/api/receipts/{receipt}/unexpected?tracker=legacy"
    assert tracker_request("admin", "PUT", malformed, purchase)[0] == 404
    wrong_tracker = f"/api/receipts/{receipt}?tracker={private}"
    assert tracker_request("guest", "PUT", wrong_tracker, purchase)[0] == 404
    assert tracker_request("admin", "PUT", receipt_path, purchase)[0] == 200
    assert (
        tracker_request("guest", "PUT", receipt_path, {**purchase, "items": []})[0]
        == 409
    )
    saved = json.loads(tracker_request("guest", "GET", insights_path)[1])[0]
    assert len(saved["items"]) == 2
    ids = [item["id"] for item in saved["items"]]
    category_edit = {"item_ids": ids[:1], "field": "category", "value": "Fruit"}
    rename = {"item_ids": ids, "field": "name", "value": "Honeycrisp apples"}
    assert tracker_request("", "PUT", edit_path, rename)[0] == 401
    assert (
        tracker_request(
            "guest", "PUT", f"/api/insights/items?tracker={private}", rename
        )[0]
        == 400
    )
    assert (
        tracker_request(
            "guest", "PUT", edit_path, {**rename, "item_ids": [ids[0], "unknown"]}
        )[0]
        == 400
    )
    assert json.loads(tracker_request("guest", "GET", insights_path)[1])[0] == saved
    editor = json.loads(tracker_request("admin", "GET", receipt_path)[1])
    assert tracker_request("guest", "PUT", edit_path, category_edit)[0] == 200
    stale = {**purchase, "revision": editor["revision"]}
    assert tracker_request("admin", "PUT", receipt_path, stale)[0] == 409
    assert tracker_request("guest", "PUT", edit_path, rename)[0] == 200
    updated = json.loads(tracker_request("guest", "GET", insights_path)[1])[0]
    assert updated["total_cents"] == 385
    assert [
        (
            item["id"],
            item["raw_name"],
            item["name"],
            item["price_cents"],
            item["category"],
        )
        for item in updated["items"]
    ] == [
        (ids[0], "APPLES", "Honeycrisp apples", 185, "Fruit"),
        (ids[1], "APPLES", "Honeycrisp apples", 200, "Uncategorized"),
    ]
    with store.connect(tmp_path) as connection:
        assert (
            item_rules.category_for_item(connection, "Market", "4131", "APPLES")
            == "Fruit"
        )
        assert item_rules.name_for_item(connection, "Market", "9999", "APPLES") == (
            "Honeycrisp apples"
        )
        assert item_rules.name_for_item(
            connection, "Market", "4131", "CHANGED LABEL"
        ) == ("Honeycrisp apples")
        assert (
            item_rules.name_for_item(connection, "Market", "4131", "APPLES", private)
            is None
        )
    learned = json.loads(
        tracker_request("guest", "GET", "/api/learned-rules?tracker=legacy")[1]
    )
    assert {item["item_key"] for item in learned["name"]} == {
        "code:4131",
        "text:apples",
    }
    assert learned["category"][0]["value"] == "Fruit"
    return updated, rename


def _archive_categories(
    insights_path: str, updated: dict[str, Any], private: str
) -> None:
    """Check owner-only category management and preserved purchases.

    Parameters
    ----------
    insights_path : str
        Purchase insights resource path.
    updated : dict[str, Any]
        Purchase after the member’s item edits.
    private : str
        Identifier of the guest’s separate tracker.
    """
    archive_path = "/api/trackers/legacy/archive-category"
    assert tracker_request("guest", "POST", archive_path, {"name": "Fruit"})[0] == 404
    assert tracker_request("admin", "POST", archive_path, {"name": "Fruit"})[0] == 200
    assert "Fruit" not in json.loads(
        tracker_request("guest", "GET", "/api/categories?tracker=legacy")[1]
    )
    assert "Fruit" in json.loads(
        tracker_request("guest", "GET", f"/api/categories?tracker={private}")[1]
    )
    assert json.loads(tracker_request("guest", "GET", insights_path)[1])[0] == updated
    assert (
        tracker_request(
            "admin", "POST", "/api/trackers/legacy/restore-category", {"name": "Fruit"}
        )[0]
        == 200
    )
    assert "Fruit" in json.loads(
        tracker_request("guest", "GET", "/api/categories?tracker=legacy")[1]
    )
    counts_path = "/api/trackers/legacy/category-counts"
    assert tracker_request("guest", "GET", counts_path)[0] == 404
    assert json.loads(tracker_request("admin", "GET", counts_path)[1])["Fruit"] == 1
    assert (
        tracker_request(
            "admin", "POST", archive_path, {"name": "Fruit", "expected_count": 2}
        )[0]
        == 400
    )
    assert json.loads(tracker_request("guest", "GET", insights_path)[1])[0] == updated
    assert (
        tracker_request(
            "admin", "POST", archive_path, {"name": "Fruit", "expected_count": 1}
        )[0]
        == 200
    )
    moved = json.loads(tracker_request("guest", "GET", insights_path)[1])[0]
    assert [item["category"] for item in moved["items"]] == ["Uncategorized"] * 2
    assert moved["total_cents"] == updated["total_cents"]


def _edit_rules(tmp_path: Path, private: str) -> None:
    """Verify rule creation, scoped editing, and deletion.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery database directory.
    private : str
        Identifier of the guest’s separate tracker.
    """
    rule_path = "/api/rules?tracker=legacy"
    explicit = {
        "merchant": "Market",
        "match_text": "MILK",
        "name": "Milk",
        "category": "Dairy",
    }
    status, response = tracker_request("guest", "POST", rule_path, explicit)
    assert status == 201
    identity = {"kind": "explicit", "id": json.loads(response)["id"]}
    assert (
        tracker_request(
            "guest",
            "PUT",
            f"/api/rules?tracker={private}",
            {**identity, "action": "delete"},
        )[0]
        == 404
    )
    assert (
        tracker_request(
            "guest",
            "PUT",
            rule_path,
            {**identity, **explicit, "action": "update", "name": "Whole milk"},
        )[0]
        == 200
    )
    assert any(
        rule["name"] == "Whole milk"
        for rule in json.loads(tracker_request("guest", "GET", rule_path)[1])
    )
    assert (
        tracker_request("guest", "PUT", rule_path, {**identity, "action": "delete"})[0]
        == 200
    )
    learned_rule = {"kind": "name", "merchant": "market", "item_key": "code:4131"}
    assert (
        tracker_request(
            "guest",
            "PUT",
            rule_path,
            {**learned_rule, "action": "update", "value": "Apple"},
        )[0]
        == 200
    )
    with store.connect(tmp_path) as connection:
        assert item_rules.name_for_item(connection, "Market", "4131", "") == "Apple"
    assert (
        tracker_request(
            "guest", "PUT", rule_path, {**learned_rule, "action": "delete"}
        )[0]
        == 200
    )
    with store.connect(tmp_path) as connection:
        assert item_rules.name_for_item(connection, "Market", "4131", "") is None
        assert (
            item_rules.name_for_item(connection, "Market", "", "APPLES")
            == "Honeycrisp apples"
        )


def _remove_guest(
    photo_path: str, draft_path: str, edit_path: str, rename: dict[str, Any]
) -> None:
    """Verify that removing membership immediately revokes access.

    Parameters
    ----------
    photo_path : str
        Resource path of the protected photo.
    draft_path : str
        Resource path of the review draft.
    edit_path : str
        Resource path for changing purchase items.
    rename : dict[str, Any]
        Update payload targeting previously visible purchases.
    """
    assert (
        tracker_request(
            "admin",
            "POST",
            "/api/trackers/legacy/remove-member",
            {
                "id": "guest",
            },
        )[0]
        == 200
    )
    assert tracker_request("guest", "GET", photo_path)[0] == 404
    assert tracker_request("guest", "GET", "/api/insights?tracker=legacy")[0] == 404
    assert (
        tracker_request("guest", "PUT", draft_path, {"merchant": "Removed"})[0] == 404
    )
    assert tracker_request("guest", "PUT", edit_path, rename)[0] == 404
