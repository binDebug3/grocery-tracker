"""Verify purchase insights, links, and history queries."""

from __future__ import annotations

from pathlib import Path

import pytest

from grocery_tracker.data import store


def test_insights_include_only_confirmed_purchases(tmp_path: Path) -> None:
    """Keep unfinished receipts out of spending and price analysis.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        store.create_receipt(connection, "images/pending.jpg", None)
        confirmed_id = store.create_receipt(connection, "images/confirmed.jpg", None)
        store.save_review(
            connection,
            confirmed_id,
            {
                "merchant": "Smith's",
                "purchased_at": "2025-04-12",
                "city": "Provo",
                "total_cents": 147,
                "items": [
                    {
                        "name": "Bananas",
                        "category": "Fruit",
                        "quantity": "2.67",
                        "unit": "lb",
                        "price_cents": 147,
                    }
                ],
            },
        )
        purchases = store.list_insight_purchases(connection)
    assert len(purchases) == 1
    assert purchases[0]["id"] == confirmed_id
    assert purchases[0]["items"][0]["unit"] == "lb"


def test_insights_preserves_measured_quantities_and_normalizes_prices(
    tmp_path: Path,
) -> None:
    """Compare weight units while keeping each counts and missing weights distinct.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated grocery database directory.
    """
    units = [
        ("1", "lb", 1.0, "lb"),
        ("16", "oz", 1.0, "lb"),
        ("0.45359237", "kg", 1.0, "lb"),
        ("453.59237", "grams", 1.0, "lb"),
        ("2", "each", 2.0, "each"),
        ("3", "fl oz", 3.0, "fl oz"),
        ("", "kg", None, "lb"),
    ]
    with store.connect(tmp_path) as connection:
        receipt = store.create_receipt(connection, "images/weights.jpg", None)
        assert store.save_review(
            connection,
            receipt,
            {
                "items": [
                    {
                        "name": "Apples",
                        "quantity": quantity,
                        "unit": unit,
                        "price_cents": 300,
                    }
                    for quantity, unit, _, _ in units
                ],
            },
        )
        (purchase,) = store.list_insight_purchases(connection)
        for item, (quantity, unit, comparable, basis) in zip(
            purchase["items"], units, strict=True
        ):
            assert (item["quantity"], item["unit"]) == (quantity, unit)
            assert item["comparison_unit"] == basis
            assert item["comparison_quantity"] == pytest.approx(comparable)


def test_linked_history_and_line_search(tmp_path: Path) -> None:
    """Keep linked identities and receipt line matches scoped to the tracker.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, None, None)
        store.save_review(
            connection,
            receipt_id,
            {
                "merchant": "Market",
                "items": [
                    {
                        "name": "Zucchini",
                        "raw_name": "ZUC EACH",
                        "item_code": "0478",
                        "quantity": "1",
                        "unit": "each",
                        "price_cents": 249,
                    },
                    {
                        "name": "Squash",
                        "raw_name": "SQUASH LB",
                        "quantity": "2",
                        "unit": "lb",
                        "price_cents": 462,
                    },
                ],
            },
        )
        connection.execute("INSERT INTO trackers (id, name) VALUES ('other', 'Other')")
        connection.commit()
        each = ["zucchini", "each"]
        weight = ["squash", "lb"]
        payload = {
            "action": "link",
            "source": each,
            "target": weight,
            "members": [each, weight],
        }
        assert (
            store.list_purchase_history_links(connection, store.DEFAULT_TRACKER) == {}
        )
        with pytest.raises(ValueError, match="unavailable"):
            store.change_purchase_history_links(connection, "other", payload)
        links = store.change_purchase_history_links(
            connection, store.DEFAULT_TRACKER, payload
        )
        group_id = next(iter(links))
        assert links[group_id] == [each, weight]
        assert store.list_purchase_history_links(connection, "other") == {}
        for query in ("Zucchini", "ZUC EACH", "0478", "$2.49", "2.49"):
            assert store.search_receipt_lines(
                connection, store.DEFAULT_TRACKER, query
            ) == [receipt_id]
            assert store.search_receipt_lines(connection, "other", query) == []

        purchase = store.list_insight_purchases(connection)[0]
        item = next(item for item in purchase["items"] if item["name"] == "Squash")
        assert item["comparison_unit"] == "lb"
        store.update_insight_items(
            connection,
            store.DEFAULT_TRACKER,
            {"field": "name", "item_ids": [item["id"]], "value": "Zucchini"},
        )

    with store.connect(tmp_path) as connection:
        weight = ["zucchini", "lb"]
        assert store.list_purchase_history_links(connection, store.DEFAULT_TRACKER) == {
            group_id: [each, weight]
        }
        assert (
            store.change_purchase_history_links(
                connection,
                store.DEFAULT_TRACKER,
                {
                    "action": "unlink",
                    "source": each,
                    "target": weight,
                    "members": [each, weight],
                },
            )
            == {}
        )
