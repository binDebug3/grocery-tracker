"""Verify category and item rules across receipt reviews."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from grocery_tracker.data import item_rules, store


def test_confirmed_categories_follow_store_codes_and_printed_names(
    tmp_path: Path,
) -> None:
    """Reuse confirmed categories on repeat items, without cross-store matches.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/first.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Walmart",
                "items": [
                    {
                        "raw_name": "GV ELBOW 16",
                        "item_code": "078742209970",
                        "name": "Elbow pasta",
                        "category": "Pasta",
                        "price_cents": 136,
                    },
                    {
                        "raw_name": "APPLES",
                        "name": "Apples",
                        "category": "Fruit",
                        "price_cents": 200,
                    },
                ],
            },
        )
        assert "Pasta" in item_rules.list_categories(connection)
        assert (
            item_rules.category_for_item(
                connection, "walmart", "078742209970", "DIFFERENT LABEL"
            )
            == "Pasta"
        )
        assert (
            item_rules.category_for_item(connection, "Walmart", "", "apples") == "Fruit"
        )
        assert (
            item_rules.category_for_item(
                connection, "Other store", "078742209970", "GV ELBOW 16"
            )
            is None
        )

        repeat_id = store.create_receipt(connection, "images/repeat.jpg", None)
        store.save_ocr_result(
            connection,
            repeat_id,
            "rapidocr",
            "1",
            [
                {"text": "Walmart"},
                {"text": "GV ELBOW 16 078742209970 F 1.36"},
                {"text": "APPLES 2.00"},
                {"text": "TOTAL 3.36"},
            ],
        )
        receipt = store.get_receipt(connection, repeat_id)
        assert receipt is not None
        assert [item["category"] for item in receipt["suggestions"]["items"]] == [
            "Pasta",
            "Fruit",
        ]
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Walmart",
                "items": [
                    {
                        "raw_name": "GV ELBOW 16",
                        "item_code": "078742209970",
                        "name": "Elbow pasta",
                        "category": "Grains",
                        "price_cents": 136,
                    }
                ],
            },
        )
        assert (
            item_rules.category_for_item(
                connection, "Walmart", "078742209970", "GV ELBOW 16"
            )
            == "Grains"
        )


def test_rule_suggestions_include_ocr_and_saved_labels(tmp_path: Path) -> None:
    """Offer prior stores and purchase names for substring rule matching.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_ocr_result(
            connection,
            receipt_id,
            "rapidocr",
            "3.10",
            [{"text": "Walmart"}, {"text": "GV MILK 2.39"}, {"text": "TOTAL 2.39"}],
        )
        item_rules.create_rule(
            connection,
            {
                "merchant": "Walmart",
                "match_text": "GV MILK",
                "name": "Milk",
                "category": "Dairy",
            },
        )
        suggestions = item_rules.list_rule_suggestions(connection)
    assert "Walmart" in suggestions["merchant"]
    assert "GV MILK" in suggestions["match_text"]
    assert "Milk" in suggestions["name"]


def test_store_rule_beats_shared_rule(tmp_path: Path) -> None:
    """Prefer a merchant-specific match over a shared text rule.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        item_rules.create_rule(
            connection,
            {
                "merchant": "",
                "match_text": "APPLES",
                "name": "Apples",
                "category": "Fruit",
            },
        )
        item_rules.create_rule(
            connection,
            {
                "merchant": "Smith's",
                "match_text": "APPLES HONEYCRISP",
                "name": "Honeycrisp apples",
                "category": "Fruit",
            },
        )
        match = item_rules.match_rule(connection, "Smith's", "APPLES HONEYCRISP")
    assert match is not None
    assert match["name"] == "Honeycrisp apples"


def test_category_history_recovers_missing_code_and_store_punctuation(
    tmp_path: Path,
) -> None:
    """Reuse a unique category from earlier confirmed items in the same store.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/first.jpg", None)
        payload: dict[str, Any] = {
            "merchant": "Smithis",
            "items": [
                {
                    "raw_name": "BABY CARROTS",
                    "name": "Baby carrots",
                    "item_code": "012345678901",
                    "category": "Vegetables",
                    "price_cents": 200,
                },
            ],
        }
        assert store.save_review(connection, receipt_id, payload)
        assert item_rules.category_for_item(
            connection, "SMITH’S", "", "Baby   Carrots"
        ) == ("Vegetables")
        assert item_rules.category_for_item(
            connection, "SMITHS", "012345678901", "CARROTS"
        ) == ("Vegetables")
        receipt_id = store.create_receipt(connection, "images/uncat.jpg", None)
        uncategorized = {
            **payload["items"][0],
            "category": "Uncategorized",
        }
        assert store.save_review(
            connection, receipt_id, {**payload, "items": [uncategorized]}
        )
        assert (
            item_rules.category_for_item(connection, "SMITH’S", "", "BABY CARROTS")
            == "Vegetables"
        )
        assert (
            item_rules.category_for_item(connection, "Other store", "", "BABY CARROTS")
            is None
        )
        receipt_id = store.create_receipt(connection, "images/second.jpg", None)
        payload["items"][0]["item_code"] = "012345678902"
        payload["items"][0]["category"] = "Other"
        assert store.save_review(connection, receipt_id, payload)
        assert (
            item_rules.category_for_item(connection, "SMITH’S", "", "BABY CARROTS")
            is None
        )


def test_category_move_keeps_custom_label_restorable(tmp_path: Path) -> None:
    """Restore a moved custom category even after its only rule was deleted.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Temporary directory for the grocery SQLite database.
    """
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        assert store.save_review(
            connection,
            receipt,
            {
                "merchant": "Market",
                "items": [
                    {"name": "Tea", "category": "Hot drinks", "price_cents": 300}
                ],
            },
        )
        assert item_rules.change_rule(
            connection,
            store.DEFAULT_TRACKER,
            {
                "kind": "category",
                "action": "delete",
                "merchant": "market",
                "item_key": "text:tea",
            },
        )
        connection.execute("DROP TABLE restored_categories")
        connection.execute("PRAGMA user_version = 2")
    with store.connect(tmp_path) as connection:
        item_rules.set_category_archived(
            connection, store.DEFAULT_TRACKER, "Hot drinks", True, expected_count=1
        )
        assert "Hot drinks" not in item_rules.list_categories(connection)
        item_rules.set_category_archived(
            connection, store.DEFAULT_TRACKER, "Hot drinks", False
        )
        assert "Hot drinks" in item_rules.list_categories(connection)
        restored = store.get_receipt(connection, receipt)
        assert restored is not None
        assert restored["items"][0]["category"] == "Uncategorized"
