"""Verify database upgrades preserve existing grocery data."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from grocery_tracker.data import item_rules, store


def test_existing_categories_are_migrated_once(tmp_path: Path) -> None:
    """Preserve categories from confirmed receipts when upgrading storage.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/old.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "raw_name": "CHEESE",
                        "name": "Cheese",
                        "category": "Dairy",
                        "price_cents": 300,
                    }
                ],
            },
        )
        connection.execute("DROP TABLE item_categories")
        connection.execute("ALTER TABLE items DROP COLUMN item_code")
        connection.execute("PRAGMA user_version = 0")
    with store.connect(tmp_path) as connection:
        assert (
            item_rules.category_for_item(connection, "Market", "", "CHEESE") == "Dairy"
        )
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["items"][0]["item_code"] == ""
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "raw_name": "CHEESE 2",
                        "item_code": "123456789012",
                        "name": "Cheese",
                        "category": "Dairy",
                        "price_cents": 350,
                    }
                ],
            },
        )
        migrated = store.get_receipt(connection, receipt_id)
        assert migrated is not None
        assert migrated["items"][0]["item_code"] == "123456789012"
        assert migrated["items"][0]["category"] == "Dairy"


def test_existing_receipt_database_adds_tax_without_losing_data(tmp_path: Path) -> None:
    """Upgrade existing receipt storage while retaining the saved rows.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/old.jpg", None)
    with sqlite3.connect(tmp_path / "grocery.sqlite") as connection:
        connection.execute("ALTER TABLE receipts DROP COLUMN tax_cents")
        connection.execute("PRAGMA user_version = 0")
    with store.connect(tmp_path) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["tax_cents"] is None
        assert receipt["receipt_image"] == "images/old.jpg"


def test_tracker_migration_preserves_legacy_history(tmp_path: Path) -> None:
    """Import legacy grocery records once and keep their existing identifiers.

    Parameters
    ----------
    tmp_path : Path
        Temporary database directory for the legacy migration.
    """
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        store.save_review(
            connection,
            receipt,
            {
                "merchant": "Market",
                "total_cents": 350,
                "items": [
                    {
                        "raw_name": "APP",
                        "name": "Apple",
                        "remember_name": True,
                        "category": "Fruit",
                        "price_cents": 350,
                    }
                ],
            },
        )
        rule = item_rules.create_rule(
            connection,
            {
                "match_text": "APPLE",
                "name": "Apple",
                "category": "Fruit",
            },
        )
        pending = store.create_receipt(connection, "images/pending.jpg", None)
        store.save_review_draft(
            connection, pending, {"merchant": "Draft Market", "items": []}
        )
        store.save_ocr_result(connection, pending, "ocr", "1", [{"text": "MILK 2.00"}])
        store.set_receipt_trashed(connection, pending, True)
        for table in ("receipts", "rules"):
            connection.execute("DROP INDEX IF EXISTS receipts_tracker")
            connection.execute(f"ALTER TABLE {table} DROP COLUMN tracker_id")
        for table, value in (("item_names", "name"), ("item_categories", "category")):
            connection.execute(f"ALTER TABLE {table} RENAME TO current_{table}")
            connection.execute(
                f"CREATE TABLE {table} (merchant TEXT, item_key TEXT, {value} TEXT, "
                "PRIMARY KEY (merchant, item_key))"
            )
            connection.execute(
                f"INSERT INTO {table} SELECT merchant, item_key, {value} "
                f"FROM current_{table}"
            )
            connection.execute(f"DROP TABLE current_{table}")
        connection.execute("DROP TABLE tracker_invites")
        connection.execute("DROP TABLE tracker_members")
        connection.execute("DROP TABLE trackers")
        connection.execute("DROP TRIGGER receipt_revision_after_item_edit")
        connection.execute("ALTER TABLE receipts DROP COLUMN revision")
        connection.execute("PRAGMA user_version = 0")

    for configured_admin in ("owner-subject", "different-admin"):
        with store.connect(tmp_path, initial_owner=configured_admin) as connection:
            assert [
                tuple(row)
                for row in connection.execute(
                    "SELECT tracker_id, user_id, role FROM tracker_members"
                )
            ] == [("legacy", "owner-subject", "owner")]
            assert [
                purchase["total_cents"]
                for purchase in store.list_insight_purchases(connection)
            ] == [350]
            assert item_rules.list_rules(connection)[0]["id"] == rule
            assert item_rules.name_for_item(connection, "Market", "", "APP") == "Apple"
            assert (
                item_rules.category_for_item(connection, "Market", "", "APP") == "Fruit"
            )
            confirmed = store.get_receipt(connection, receipt)
            assert confirmed and confirmed["receipt_image"] == "images/receipt.jpg"
            assert confirmed["revision"] == 0
            trashed = store.get_receipt(connection, pending)
            assert trashed and trashed["deleted_at"]
            assert trashed["ocr"]["lines"] == [{"text": "MILK 2.00"}]
            assert (
                connection.execute("SELECT receipt_id FROM review_drafts").fetchone()[0]
                == pending
            )


def test_parse_comparison_migrates_and_preserves_initial_output(tmp_path: Path) -> None:
    """Keep the first automatic suggestions and the latest review distinctly.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory containing a version-one database and test receipts.
    """
    with store.connect(tmp_path) as connection:
        connection.execute("DROP TABLE receipt_parse_comparisons")
        connection.execute("DROP TABLE archived_categories")
        connection.execute("PRAGMA user_version = 1")
    first_lines = [{"text": "MILK 2.00"}]
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/receipt.jpg", None)
        item_rules.remember_item_category(
            connection, store.DEFAULT_TRACKER, "MILK 2.00", "MILK", None, "Dairy"
        )
        store.save_ocr_result(connection, receipt, "test-ocr", "1", first_lines)
        store.save_ocr_result(
            connection, receipt, "test-ocr", "2", [{"text": "EGGS 3.00"}]
        )
        review: dict[str, Any] = {
            "merchant": "Test Market",
            "total_cents": 250,
            "items": [{"name": "Whole milk", "price_cents": 250}],
        }
        assert store.save_review(connection, receipt, review)
        review["items"][0]["name"] = "Organic whole milk"
        assert store.save_review(connection, receipt, review)
        comparison = connection.execute(
            "SELECT * FROM receipt_parse_comparisons WHERE receipt_id = ?",
            (receipt,),
        ).fetchone()
        assert comparison["parser_version"]
        initial = json.loads(comparison["initial_parse_json"])
        assert initial["items"][0]["raw_name"] == "MILK"
        assert initial["items"][0]["category"] == "Dairy"
        assert json.loads(comparison["final_review_json"])["items"][0]["name"] == (
            "Organic whole milk"
        )


def test_version_nine_adds_spending_exclusions(tmp_path: Path) -> None:
    """Upgrade an existing local database and keep its receipt counted.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id: str = store.create_receipt(connection, None, None)
        assert store.save_review(
            connection,
            receipt_id,
            {"total_cents": 300, "items": [{"name": "Bread", "price_cents": 300}]},
        )
        connection.execute("DROP INDEX items_spending_exclusions")
        connection.execute("ALTER TABLE items DROP COLUMN excluded_from_spending")
        connection.execute("PRAGMA user_version = 9")

    with store.connect(tmp_path) as connection:
        receipt: dict[str, Any] | None = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["items"][0]["excluded_from_spending"] == 0
        assert store.list_insight_purchases(connection)[0]["spending_cents"] == 300
