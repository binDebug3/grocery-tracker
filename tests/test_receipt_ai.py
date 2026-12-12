"""Verify receipt AI requests and merge suggestions."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, Mock

import pytest

from grocery_tracker.receipts import receipt_ai
from grocery_tracker.receipts.receipt_parser import parse_lines


def test_ai_chat_allows_a_cold_model_load(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allow inference after a local model takes a minute to load.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture replacing the HTTP transport without waiting on a live model.
    """
    response = MagicMock()
    response.__enter__.return_value.read.return_value = (
        b'{"choices":[{"message":{"content":"ready"}}]}'
    )
    opener = Mock()
    opener.open.return_value = response
    monkeypatch.setattr(receipt_ai, "build_opener", Mock(return_value=opener))

    assert receipt_ai.chat("http://127.0.0.1/v1/chat/completions", {}) == "ready"
    assert opener.open.call_args.kwargs["timeout"] > 60


def test_ai_enriches_a_balanced_receipt(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expand printed names and fill categories while preserving saved choices.

    Parameters
    ----------
    monkeypatch : pytest.MonkeyPatch
        Fixture setting the provider's optional receipt reasoning control.
    """
    monkeypatch.setenv("GROCERY_AI_RECEIPT_REASONING_EFFORT", "none")
    lines = [
        {"text": text}
        for text in (
            "WALMART",
            "02/25/2026",
            "WT BROCCOLI 3.85",
            "MILK 2.00",
            "TOTAL 5.85",
        )
    ]
    parsed = parse_lines(lines)
    broccoli, milk = parsed["items"]
    milk.update(
        {"name": "Whole milk", "name_source": "remembered", "category": "Dairy"}
    )
    receipt = {
        "status": "needs_review",
        "deleted_at": None,
        "suggestions": parsed,
        "ocr": {"lines": lines},
    }
    check = receipt_ai.prepare_check(receipt, "fixture", ["Vegetables", "Dairy"])
    assert check is not None
    assert check["body"]["reasoning_effort"] == "none"
    prompt = json.loads(check["body"]["messages"][1]["content"])
    assert prompt["issues"] == []
    assert prompt["categories"] == ["Vegetables", "Dairy"]
    broccoli_line = broccoli["source_rows"][0]
    milk_line = milk["source_rows"][0]
    candidates = [
        (0, "name", "Broccoli", milk_line),
        (0, "category", "Invented category", broccoli_line),
        (0, "name", "Broccoli", broccoli_line),
        (0, "category", "Vegetables", broccoli_line),
        (1, "name", "Milk", milk_line),
        (1, "category", "Vegetables", milk_line),
    ]
    raw = json.dumps(
        {
            "suggestions": [
                {"row": row, "field": field, "value": value, "line_ids": [line]}
                for row, field, value, line in candidates
            ],
        }
    )
    assert [
        (proposal["field"], proposal["value"])
        for proposal in receipt_ai.read_suggestions(raw, check)
    ] == [("name", "Broccoli"), ("category", "Vegetables")]


def test_merge_shortlist_scopes_codes_and_units() -> None:
    """Budget the merge answer and scope candidates by store codes and units."""
    check = receipt_ai.prepare_merges(
        [
            {
                "merchant": "Sample Market",
                "items": [
                    {"name": "POM 12 OZ", "unit": "each", "item_code": "4131"},
                    {"name": "Pomegranate juice", "unit": "each", "item_code": "4131"},
                    {"name": "Pomegranate juice", "unit": "lb", "item_code": "4131"},
                ],
            },
            {
                "merchant": "Other Market",
                "items": [{"name": "Tea", "unit": "each", "item_code": "4131"}],
            },
        ],
        "fixture",
    )
    assert check is not None
    assert check["body"]["max_tokens"] == 10_000
    assert check["pairs"] == [
        {
            "id": 0,
            "items": ["POM 12 OZ", "Pomegranate juice"],
            "unit": "each",
            "signal": "same store item code",
        }
    ]
