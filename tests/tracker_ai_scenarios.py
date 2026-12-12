"""Exercise tracker AI endpoints with a local provider mock."""

from __future__ import annotations

import json
from email.message import Message
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

import pytest

from grocery_tracker.data import store
from grocery_tracker.receipts import receipt_ai
from tests.tracker_http import tracker_request


def check_receipt_ai_access(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    receipt: str,
    receipt_path: str,
    draft_path: str,
    private: str,
) -> Mock:
    """Check receipt AI redaction, approval, failures, and access.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery database directory.
    monkeypatch : pytest.MonkeyPatch
        Fixture for the provider configuration.
    receipt : str
        Receipt identifier.
    receipt_path : str
        Resource path of the fixture receipt.
    draft_path : str
        Resource path of the review draft.
    private : str
        Identifier of the guest’s separate tracker.

    Returns
    -------
    Mock
        Scenario state used by subsequent assertions.
    """
    ai_draft = {
        "merchant": "Shared",
        "items": [{"category": "Vegetables", "category_predicted": True}],
    }
    assert tracker_request("guest", "PUT", draft_path, ai_draft)[0] == 200
    assert json.loads(tracker_request("guest", "GET", receipt_path)[1])["draft"][
        "payload"
    ] == (ai_draft)
    monkeypatch.setenv(
        "GROCERY_AI_API_URL", "https://example.invalid/v1/chat/completions"
    )
    monkeypatch.setenv("GROCERY_AI_MODEL", "fixture-model")
    mock_chat = Mock(
        return_value=' ```json\n{"suggestions": ['
        '{"row": null, "field": "purchased_at", "value": "2026-12-02", '
        '"line_ids": [1]},'
        '{"row": null, "field": "total_cents", "value": 99999, "line_ids": [2]}'
        "]}\n``` "
    )
    monkeypatch.setattr(receipt_ai, "chat", mock_chat)
    with store.connect(tmp_path) as connection:
        store.save_ocr_result(
            connection,
            receipt,
            "fixture",
            "1",
            [
                {"text": line}
                for line in (
                    "MARKET",
                    "DATE 12/O2/2026",
                    "TOTAL 3.85",
                    "VISA 4111 1111 1111 1111",
                )
            ],
        )
        connection.execute(
            "UPDATE receipts SET status = 'needs_review' WHERE id = ?", (receipt,)
        )
    ai_settings = "/api/trackers/legacy/ai-settings"
    ai_review = f"/api/receipts/{receipt}/ai-review?tracker=legacy"
    assert (
        json.loads(tracker_request("admin", "GET", ai_settings)[1])["enabled"] is False
    )
    assert (
        json.loads(tracker_request("guest", "POST", ai_review, {})[1])["status"]
        == "skipped"
    )
    assert (
        tracker_request(
            "guest", "POST", ai_settings, {"enabled": True, "preview": True}
        )[0]
        == 404
    )
    assert (
        tracker_request(
            "admin", "POST", ai_settings, {"enabled": True, "preview": True}
        )[0]
        == 200
    )
    assert (
        tracker_request(
            "guest",
            "POST",
            ai_review.replace("tracker=legacy", f"tracker={private}"),
            {},
        )[0]
        == 404
    )
    preview = json.loads(tracker_request("guest", "POST", ai_review, {})[1])
    assert preview["status"] == "preview"
    assert "4111" not in json.dumps(preview["body"])
    assert (
        json.loads(
            tracker_request("guest", "POST", ai_review, {"approval": "stale"})[1]
        )["status"]
        == "preview"
    )
    mock_chat.assert_not_called()
    checked = json.loads(
        tracker_request("guest", "POST", ai_review, {"approval": preview["approval"]})[
            1
        ]
    )
    assert checked["status"] == "checked"
    assert [suggestion["value"] for suggestion in checked["suggestions"]] == [
        "2026-12-02"
    ]
    mock_chat.assert_called_once_with(preview["destination"], preview["body"])
    assert (
        tracker_request(
            "admin", "POST", ai_settings, {"enabled": True, "preview": False}
        )[0]
        == 200
    )
    mock_chat.side_effect = TimeoutError
    failure = json.loads(tracker_request("guest", "POST", ai_review, {})[1])
    assert failure["status"] == "unavailable"
    assert "timed out" in failure["message"]
    ai_test = "/api/trackers/legacy/test-ai"
    for failure, message in (
        (URLError(TimeoutError()), "timed out"),
        (URLError(ConnectionRefusedError()), "could not connect"),
        (
            HTTPError("https://example.invalid", 404, "Missing", Message(), None),
            "HTTP 404",
        ),
        (ValueError("invalid response"), "usable answer"),
    ):
        mock_chat.side_effect = failure
        status, body = tracker_request("admin", "POST", ai_test, {})
        assert status == 503
        assert message in json.loads(body)["error"]
    mock_chat.side_effect = None
    mock_chat.return_value = "ready"
    monkeypatch.setenv("GROCERY_AI_MODEL", "gemma4:12b-it-q4_K_M")
    monkeypatch.delenv("GROCERY_AI_RECEIPT_REASONING_EFFORT", raising=False)
    assert tracker_request("admin", "POST", ai_test, {}) == (200, b'{"status":"ready"}')
    probe = mock_chat.call_args.args[1]
    assert probe["reasoning_effort"] == "none"
    assert probe["max_tokens"] > 32
    return mock_chat


def check_ai_merge_access(
    tmp_path: Path, mock_chat: Mock, private: str, insights_path: str
) -> None:
    """Check merge suggestions, cache isolation, and invalidation.

    Parameters
    ----------
    tmp_path : Path
        Temporary grocery database directory.
    mock_chat : Mock
        Simulated provider used by the earlier receipt check.
    private : str
        Identifier of the guest’s separate tracker.
    insights_path : str
        Purchase insights resource path.
    """
    # A recommendation must remain tied to a real pair in the selected tracker.
    with store.connect(tmp_path) as connection:
        for tracker_id, name in (
            ("legacy", "Honeycrisp apple"),
            (private, "Private produce"),
        ):
            alias = store.create_receipt(
                connection, "images/alias.jpg", None, tracker_id
            )
            assert store.save_review(
                connection,
                alias,
                {
                    "merchant": "Fixture Merchant",
                    "items": [{"name": name, "price_cents": 200}],
                },
            )
    ai_settings = "/api/trackers/legacy/ai-settings"
    ai_merge = "/api/insights/merge-suggestions?tracker=legacy"
    assert (
        tracker_request(
            "admin", "POST", ai_settings, {"enabled": True, "preview": True}
        )[0]
        == 200
    )
    assert tracker_request("outsider", "POST", ai_merge, {})[0] == 404
    mock_chat.reset_mock(side_effect=True)
    mock_chat.return_value = json.dumps(
        {
            "suggestions": [
                {"id": 0, "reason": "Singular and plural forms"},
                {"id": 1, "reason": "Unknown pair"},
                {"id": 0, "reason": "Repeat"},
            ]
        }
    )
    merge_preview = json.loads(tracker_request("guest", "POST", ai_merge, {})[1])
    assert merge_preview["status"] == "preview"
    preview_data = json.loads(merge_preview["body"]["messages"][1]["content"])
    assert preview_data == [
        {
            "id": 0,
            "items": ["Honeycrisp apple", "Honeycrisp apples"],
            "unit": "each",
            "signal": "similar names",
        }
    ]
    mock_chat.assert_not_called()
    reviewed = json.loads(
        tracker_request(
            "guest", "POST", ai_merge, {"approval": merge_preview["approval"]}
        )[1]
    )
    assert [suggestion["items"] for suggestion in reviewed["suggestions"]] == [
        ["Honeycrisp apple", "Honeycrisp apples"],
    ]
    assert json.loads(
        tracker_request("guest", "POST", ai_merge, {"known": reviewed["revision"]})[1]
    ) == {"status": "unchanged"}
    assert json.loads(tracker_request("admin", "POST", ai_merge, {})[1]) == reviewed
    mock_chat.assert_called_once()
    saved_names = {
        item["name"]
        for entry in json.loads(tracker_request("guest", "GET", insights_path)[1])
        for item in entry["items"]
    }
    assert saved_names == {"Honeycrisp apple", "Honeycrisp apples"}
    with store.connect(tmp_path) as connection:
        connection.execute(
            "UPDATE items SET price_cents = 225 WHERE name = 'Honeycrisp apple'"
        )
    assert json.loads(tracker_request("guest", "POST", ai_merge, {})[1]) == reviewed
    mock_chat.assert_called_once()
    with store.connect(tmp_path) as connection:
        connection.execute(
            "UPDATE items SET name = 'Honeycrisp apples bag' "
            "WHERE name = 'Honeycrisp apple'"
        )
    changed = json.loads(tracker_request("guest", "POST", ai_merge, {})[1])
    assert changed["status"] == "preview"
    assert changed["approval"] != reviewed["revision"]
    mock_chat.assert_called_once()
    mock_chat.return_value = '{"suggestions": []}'
    new_result = json.loads(
        tracker_request("guest", "POST", ai_merge, {"approval": changed["approval"]})[1]
    )
    assert new_result["status"] == "checked"
    assert new_result["suggestions"] == []
    assert json.loads(tracker_request("admin", "POST", ai_merge, {})[1]) == new_result
    assert mock_chat.call_count == 2
