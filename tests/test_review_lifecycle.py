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
            "items": [{"name": "Chicken", "price_text": ""}],
        }
        assert store.save_review_draft(connection, receipt_id, draft)
    with store.connect(tmp_path) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["status"] == "uploaded"
        assert receipt["items"] == []
        assert receipt["draft"]["payload"] == draft
        with pytest.raises(ValueError, match="Draft items"):
            store.save_review_draft(connection, receipt_id, {"items": "invalid"})
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [{"name": "Chicken", "category": "Meat", "price_cents": 1200}],
            },
        )
        confirmed = store.get_receipt(connection, receipt_id)
        assert confirmed is not None
        assert confirmed["draft"] is None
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
