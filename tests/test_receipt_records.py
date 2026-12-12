"""Verify receipt capture, editing, and duplicate detection."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest

from grocery_tracker.data import item_rules, store


def test_ocr_suggestions_prefill_without_confirming(tmp_path: Path) -> None:
    """Offer item and header details while preserving review authority.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    lines = [
        {"text": text}
        for text in [
            "TEST GROCERY",
            "123 SAMPLE STREET",
            "BOISE ID 83702",
            "MILK 2.39",
            "APPLES 4.50",
            "SUBTOTAL 6.89",
            "TAX 0.00",
            "TOTAL 6.89",
            "VISA 6.89",
            "11/14/2026",
        ]
    ]
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_ocr_result(connection, receipt_id, "rapidocr", "3.10", lines)
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["status"] == "uploaded"
    assert receipt["merchant"] == ""
    assert receipt["items"] == []
    assert receipt["suggestions"]["merchant"] == "TEST GROCERY"
    assert receipt["suggestions"]["purchased_at"] == "2026-11-14"
    assert receipt["suggestions"]["zip_code"] == "83702"
    assert receipt["suggestions"]["total_cents"] == 689
    assert receipt["suggestions"]["subtotal_cents"] == 689
    assert receipt["suggestions"]["tax_cents"] == 0
    assert [item["name"] for item in receipt["suggestions"]["items"]] == [
        "MILK",
        "APPLES",
    ]


def test_receipt_preserves_original_and_review(tmp_path: Path) -> None:
    """Confirm that review changes records without changing source images.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    image = b"\xff\xd8\xffsample-image"
    original = store.save_image(tmp_path, base64.b64encode(image).decode())
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, original, None)
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Smith's",
                "purchased_at": "2025-04-12",
                "city": "Provo",
                "state": "UT",
                "zip_code": "84601",
                "total_cents": 3017,
                "tax_cents": 12,
                "items": [
                    {
                        "raw_name": "DOLE BANANAS",
                        "name": "Bananas",
                        "category": "Fruit",
                        "quantity": "2.67",
                        "unit": "lb",
                        "price_cents": 147,
                    }
                ],
            },
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["status"] == "confirmed"
    assert receipt["items"][0]["quantity"] == "2.67"
    assert receipt["tax_cents"] == 12
    assert (tmp_path / original).read_bytes() == image


def test_invalid_review_does_not_erase_items(tmp_path: Path) -> None:
    """Reject invalid replacement data before touching confirmed items.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/sample.jpg", None)
        store.save_review(
            connection,
            receipt_id,
            {
                "items": [{"name": "Milk", "price_cents": 200}],
            },
        )
        with pytest.raises(ValueError, match="price"):
            store.save_review(
                connection,
                receipt_id,
                {
                    "items": [{"name": "Milk", "price_cents": -1}],
                },
            )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["items"][0]["name"] == "Milk"


def test_ocr_rerun_preserves_confirmed_purchase(tmp_path: Path) -> None:
    """Keep machine-read evidence separate from a corrected purchase.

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
            "3.10.0",
            [{"text": "BANANAS 1.47", "confidence": 0.93, "box": []}],
        )
        store.save_review(
            connection,
            receipt_id,
            {"items": [{"name": "Bananas", "price_cents": 147}]},
        )
        store.save_ocr_result(connection, receipt_id, "rapidocr", "3.10.0", [])
        receipt = store.get_receipt(connection, receipt_id)
        run_count = connection.execute(
            "SELECT COUNT(*) FROM ocr_results WHERE receipt_id = ?", (receipt_id,)
        ).fetchone()[0]
    assert receipt is not None
    assert receipt["status"] == "confirmed"
    assert receipt["items"][0]["name"] == "Bananas"
    assert receipt["ocr"]["lines"] == []
    assert run_count == 2


def test_reconciliation_finds_only_saved_uploads(tmp_path: Path) -> None:
    """Retry an upload after processing was unavailable.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        pending_id = store.create_receipt(connection, "images/pending.jpg", None)
        confirmed_id = store.create_receipt(connection, "images/confirmed.jpg", None)
        store.save_review(connection, confirmed_id, {"items": []})
        pending = store.list_uploaded_receipt_ids(connection)
    assert pending == [pending_id]


def test_confirm_review_accepts_parsed_produce_code(tmp_path: Path) -> None:
    """Keep short produce codes through confirmation and category lookup.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/produce.jpg", None)
        assert store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "name": "Carrots",
                        "item_code": "4094",
                        "category": "Vegetables",
                        "price_cents": 89,
                    },
                ],
            },
        )
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert receipt["items"][0]["item_code"] == "4094"
        assert item_rules.category_for_item(connection, "Market", "4094", "CRT") == (
            "Vegetables"
        )


def test_duplicate_receipts_matches_pending_ocr_and_ignores_trash(
    tmp_path: Path,
) -> None:
    """Match both parsed and reviewed receipts and ignore unavailable candidates.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated directory for the fixture database.
    """
    with store.connect(tmp_path) as connection:
        original = store.create_receipt(connection, "images/a.jpg", None)
        archived = store.create_receipt(connection, "images/b.jpg", None)
        other = store.create_receipt(connection, "images/c.jpg", None)
        parsed = store.create_receipt(connection, "images/d.jpg", None)
        for identifier, name in (
            (original, "Fixture's Market"),
            (archived, "Fixtures Market"),
            (other, "Other Market"),
        ):
            assert store.save_review(
                connection,
                identifier,
                {"merchant": name, "purchased_at": "2026-12-02", "total_cents": 385},
            )
        store.set_receipt_trashed(connection, archived, True)
        store.save_ocr_result(
            connection,
            parsed,
            "fixture",
            "1",
            [
                {"text": line}
                for line in ("FIXTURES MARKET", "12/02/2026", "MILK 3.85", "TOTAL 3.85")
            ],
        )
        connection.execute(
            "UPDATE receipts SET status = 'needs_review' WHERE id = ?", (parsed,)
        )
        new_receipt = store.get_receipt(connection, parsed)
        assert new_receipt is not None
        assert [
            row["id"] for row in store.duplicate_receipts(connection, new_receipt)
        ] == [original]
        saved = store.get_receipt(connection, original)
        assert saved is not None
        assert [row["id"] for row in store.duplicate_receipts(connection, saved)] == [
            parsed
        ]
        assert (
            store.find_receipt_photo(connection, store.DEFAULT_TRACKER, "images/b.jpg")
            is None
        )
