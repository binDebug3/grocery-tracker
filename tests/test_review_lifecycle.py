"""Verify review drafts and recoverable receipt removal."""

from __future__ import annotations

from pathlib import Path

import pytest

from grocery_tracker.data import store


def test_incomplete_review_draft_survives_reopen_and_clears_on_confirm(
    tmp_path: Path,
) -> None:
    """Store partial fields without changing confirmed purchase data.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt database.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/source.jpg", None)
        draft = {
            "fields": {"merchant": "Market", "total": "12."},
            "items": [
                {"name": "Chicken", "price_text": "", "excluded_from_spending": True}
            ],
        }
        assert store.save_review_draft(connection, receipt_id, draft)
    with store.connect(tmp_path) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["status"] == "uploaded"
        assert receipt["items"] == []
        assert receipt["draft"]["payload"] == draft
        assert store.list_receipts(connection)[0]["has_excluded_items"]
        with pytest.raises(ValueError, match="Draft items"):
            store.save_review_draft(connection, receipt_id, {"items": "invalid"})
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "total_cents": 1200,
                "items": [
                    {
                        "name": "Chicken",
                        "category": "Meat",
                        "price_cents": 1200,
                        "excluded_from_spending": True,
                    }
                ],
            },
        )
        confirmed = store.get_receipt(connection, receipt_id)
        assert confirmed is not None
        assert confirmed["draft"] is None
        assert confirmed["items"][0]["excluded_from_spending"]
        assert store.list_insight_purchases(connection)[0]["spending_cents"] == 0
        assert not store.save_review_draft(connection, receipt_id, draft)


def test_trash_hides_duplicate_without_removing_shared_photo(tmp_path: Path) -> None:
    """Remove one duplicate from active views and allow restoration.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt database.
    """
    with store.connect(tmp_path) as connection:
        kept = store.create_receipt(connection, "images/same.jpg", None)
        duplicate = store.create_receipt(connection, "images/same.jpg", None)
        assert store.set_receipt_trashed(connection, duplicate, True)
        rows = store.list_receipts(connection)
        assert sum(row["deleted_at"] is None for row in rows) == 1
        assert store.get_receipt(connection, kept) is not None
        assert store.get_receipt(connection, duplicate) is not None
        assert duplicate not in store.list_uploaded_receipt_ids(connection)
        assert not store.save_review_draft(connection, duplicate, {"items": []})
        assert not store.save_review(connection, duplicate, {"items": []})
        assert store.set_receipt_trashed(connection, duplicate, False)
        assert duplicate in store.list_uploaded_receipt_ids(connection)


def test_discount_lines_survive_review_without_entering_insights(
    tmp_path: Path,
) -> None:
    """Persist discounts alongside purchases and exclude them from learning.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt database.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, None, None)
        discount = {"kind": "discount", "name": "Coupon", "price_cents": -200}
        items = [{"name": "Bread", "price_cents": 500}, discount]
        draft = {
            "fields": {"merchant": "Market"},
            "items": [{"kind": "discount", "name": "Coupon", "price_text": "2.00"}],
        }
        assert store.save_review_draft(connection, receipt_id, draft)
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None and receipt["draft"]["payload"] == draft

        for invalid_price in (0, 200, True):
            with pytest.raises(ValueError, match="Discount price"):
                store.save_review(
                    connection,
                    receipt_id,
                    {"items": [{**discount, "price_cents": invalid_price}]},
                )
        assert store.save_review(
            connection,
            receipt_id,
            {"merchant": "Market", "total_cents": 300, "items": items},
        )
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert [item["kind"] for item in receipt["items"]] == ["purchase", "discount"]
        assert receipt["items"][1]["price_cents"] == -200
        comparison, _ = next(
            store.receipt_comparisons(connection, store.DEFAULT_TRACKER, [receipt_id])
        )
        assert comparison["corrected_receipt"]["items"][1]["kind"] == "discount"
        purchases = store.list_insight_purchases(connection)
        assert purchases[0]["total_cents"] == 300
        assert [item["name"] for item in purchases[0]["items"]] == ["Bread"]
        assert (
            connection.execute(
                "SELECT 1 FROM item_categories WHERE item_key = 'text:coupon'"
            ).fetchone()
            is None
        )


def test_address_suggestions_use_distinct_confirmed_tracker_history(
    tmp_path: Path,
) -> None:
    """Filter matching locations and order them by the latest purchase.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt database.
    """
    with store.connect(tmp_path) as connection:
        current = store.create_receipt(connection, None, None)
        for day, street, city in (
            (1, "1 First St", "Boise"),
            (2, "2 Second St", "Meridian"),
            (3, " 1 FIRST ST ", " BOISE "),
            (4, "3 Third St", "Boise"),
        ):
            receipt_id = store.create_receipt(connection, None, None)
            assert store.save_review(
                connection,
                receipt_id,
                {
                    "merchant": "Market",
                    "street": street,
                    "city": city,
                    "state": "ID",
                    "purchased_at": f"2026-12-0{day}",
                },
            )
            if day == 4:
                assert store.set_receipt_trashed(connection, receipt_id, True)

        tracker = store.DEFAULT_TRACKER
        matches = store.suggest_receipt_addresses(
            connection, tracker, current, {"merchant": " market "}
        )
        assert [address["street"] for address in matches] == [
            "1 FIRST ST",
            "2 Second St",
        ]
        assert store.suggest_receipt_addresses(
            connection, tracker, current, {"merchant": "Market", "city": "meridian"}
        ) == [matches[1]]
        assert not store.suggest_receipt_addresses(
            connection, tracker, current, {"merchant": "Market", "street": "Typed"}
        )
        assert not store.suggest_receipt_addresses(
            connection, "other-tracker", current, {"merchant": "Market"}
        )
