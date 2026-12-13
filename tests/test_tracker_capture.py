"""Verify tracker-scoped uploads and duplicate resolution."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest

from grocery_tracker import app
from grocery_tracker.data import store
from tests.tracker_http import tracker_request


def test_tracker_receipt_capture_and_duplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tracker_receipt: str
) -> None:
    """Scope manual capture, photo uploads, and duplicate matching to trackers.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery data directory.
    monkeypatch : pytest.MonkeyPatch
        Workflow submission override.
    tracker_receipt : str
        Protected fixture receipt identifier.
    """
    receipt = tracker_receipt
    receipt_path = f"/api/receipts/{receipt}?tracker=legacy"
    status, data = tracker_request(
        "guest", "POST", "/api/trackers", {"name": "Private"}
    )
    assert status == 201
    private = json.loads(data)["id"]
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
    accept = "/api/trackers/accept"
    assert tracker_request("wrong", "POST", accept, {"token": token})[0] == 404
    assert tracker_request("guest", "POST", accept, {"token": token})[0] == 200
    upload_path = "/api/receipts?tracker=legacy"
    image = base64.b64encode(b"\xff\xd8\xfffixture").decode()
    queue = Mock()
    monkeypatch.setattr(app, "queue_receipt", queue)
    _check_manual_capture(upload_path, image, queue)
    first_status, first_data = tracker_request(
        "guest", "POST", upload_path, {"receipt_image": image}
    )
    assert first_status == 201
    first_upload = json.loads(first_data)["id"]
    conflict_status, conflict_data = tracker_request(
        "guest", "POST", upload_path, {"receipt_image": image, "name": "renamed.jpg"}
    )
    assert conflict_status == 409
    assert json.loads(conflict_data)["receipt_id"] == first_upload
    assert queue.call_count == 1
    assert (
        tracker_request(
            "guest",
            "POST",
            upload_path,
            {"receipt_image": image, "allow_duplicate": True},
        )[0]
        == 201
    )
    private_upload = f"/api/receipts?tracker={private}"
    assert (
        tracker_request("guest", "POST", private_upload, {"receipt_image": image})[0]
        == 201
    )
    duplicate_path = f"/api/receipts/{receipt}/keep-duplicate?tracker=legacy"
    with store.connect(tmp_path) as connection:
        duplicate = store.create_receipt(connection, "images/second-scan.jpg", None)
        other_tracker = store.create_receipt(
            connection, "images/cross-tracker.jpg", None, private
        )
        for identifier in (duplicate, other_tracker, receipt):
            assert store.save_review(
                connection,
                identifier,
                {
                    "merchant": "Fixture Market",
                    "purchased_at": "2026-12-02",
                    "total_cents": 385,
                },
            )
    matches = json.loads(tracker_request("guest", "GET", receipt_path)[1])[
        "duplicate_matches"
    ]
    assert [match["id"] for match in matches] == [duplicate]
    assert (
        tracker_request("guest", "POST", duplicate_path, {"receipt_id": other_tracker})[
            0
        ]
        == 404
    )
    assert (
        tracker_request("guest", "POST", duplicate_path, {"receipt_id": duplicate})[0]
        == 200
    )
    assert (
        json.loads(tracker_request("guest", "GET", receipt_path)[1])[
            "duplicate_matches"
        ]
        == []
    )
    reverse_path = f"/api/receipts/{duplicate}?tracker=legacy"
    assert (
        json.loads(tracker_request("guest", "GET", reverse_path)[1])[
            "duplicate_matches"
        ]
        == []
    )
    assert (
        tracker_request(
            "guest",
            "POST",
            "/api/trackers/legacy/invite",
            {
                "email": "other@example.test",
            },
        )[0]
        == 404
    )


def _check_manual_capture(upload_path: str, image: str, queue: Mock) -> None:
    """Verify manual capture, drafting, and confirmation without OCR.

    Parameters
    ----------
    upload_path : str
        Capture endpoint in the shared tracker.
    image : str
        Encoded fixture image rejected by manual capture.
    queue : Mock
        Workflow submitter that manual capture should never call.
    """
    manual_status, manual_data = tracker_request(
        "guest", "POST", upload_path, {"manual": True}
    )
    assert manual_status == 201
    manual_id = json.loads(manual_data)["id"]
    manual_path = f"/api/receipts/{manual_id}"
    manual = json.loads(
        tracker_request("guest", "GET", f"{manual_path}?tracker=legacy")[1]
    )
    assert manual["status"] == "needs_review"
    assert not manual["receipt_image"]
    assert manual["ocr"] is None
    assert manual["items"] == []
    assert (
        tracker_request(
            "guest", "PUT", f"{manual_path}/draft?tracker=legacy", {"items": []}
        )[0]
        == 200
    )
    assert (
        tracker_request(
            "guest",
            "PUT",
            f"{manual_path}?tracker=legacy",
            {"revision": manual["revision"], "merchant": "Manual entry", "items": []},
        )[0]
        == 200
    )
    assert (
        tracker_request(
            "guest", "POST", upload_path, {"manual": True, "receipt_image": image}
        )[0]
        == 400
    )
    queue.assert_not_called()


def test_spending_exclusions_preserve_receipt_lines(
    tmp_path: Path, tracker_receipt: str
) -> None:
    """Apply and reverse exclusions through the authorized receipt API.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery data directory.
    tracker_receipt : str
        Protected fixture receipt identifier.
    """
    with store.connect(tmp_path) as connection:
        assert store.save_review(
            connection,
            tracker_receipt,
            {
                "total_cents": 1200,
                "items": [
                    {"name": "Bread", "price_cents": 400},
                    {"name": "Coffee", "price_cents": 800},
                ],
            },
        )
        receipt: dict[str, Any] | None = store.get_receipt(connection, tracker_receipt)
    assert receipt is not None
    item_id: str = receipt["items"][1]["id"]
    revision: int = receipt["revision"]
    route: str = f"/api/receipts/{tracker_receipt}/spending-exclusions?tracker=legacy"
    change: dict[str, object] = {"revision": revision, "changes": {item_id: True}}
    assert tracker_request("guest", "PUT", route, change)[0] == 404
    invalid: dict[str, object] = {
        "revision": revision,
        "changes": {item_id: True, "missing": True},
    }
    assert tracker_request("admin", "PUT", route, invalid)[0] == 409
    assert tracker_request("admin", "PUT", route, change)[0] == 200
    assert tracker_request("admin", "PUT", route, change)[0] == 409

    with store.connect(tmp_path) as connection:
        saved: dict[str, Any] | None = store.get_receipt(connection, tracker_receipt)
        assert saved is not None and saved["total_cents"] == 1200
        assert saved["items"][1]["id"] == item_id
        assert saved["items"][1]["price_cents"] == 800
        assert saved["items"][1]["excluded_from_spending"]
        insights: list[dict[str, Any]] = store.list_insight_purchases(connection)
        assert insights[0]["total_cents"] == 1200
        assert insights[0]["spending_cents"] == 400
        assert store.list_receipts(connection)[0]["has_excluded_items"]
        revision = saved["revision"]
    assert (
        tracker_request(
            "admin", "PUT", route, {"revision": revision, "changes": {item_id: False}}
        )[0]
        == 200
    )
    with store.connect(tmp_path) as connection:
        assert store.list_insight_purchases(connection)[0]["spending_cents"] == 1200
        assert not store.list_receipts(connection)[0]["has_excluded_items"]
