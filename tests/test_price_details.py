"""Verify comparison details survive database upgrades and tracker filtering."""

from pathlib import Path

from grocery_tracker.data import store


def test_price_details_are_scoped_and_cascade(tmp_path: Path) -> None:
    """Keep saved details scoped to their receipt and delete them with the item.

    Parameters
    ----------
    tmp_path : Path
        Isolated database directory.
    """
    connection = store.connect(tmp_path)
    with connection:
        connection.execute(
            "INSERT INTO receipts (id, status, receipt_image, purchased_at) "
            "VALUES ('receipt', 'confirmed', 'sample.png', '2026-12-10')"
        )
        connection.execute(
            "INSERT INTO items (id, receipt_id, position, raw_name, name, category, "
            "quantity, unit, price_cents) VALUES "
            "('item', 'receipt', 0, 'EGGS', 'Eggs', 'Dairy', '1', 'each', 500)"
        )
        connection.execute(
            "INSERT INTO price_details VALUES "
            '(\'item\', \'{"variant": "Grade A dozen", "confirmed": true}\')'
        )
    assert (
        store.list_insight_purchases(connection)[0]["items"][0]["price_details"][
            "variant"
        ]
        == "Grade A dozen"
    )
    assert store.list_insight_purchases(connection, "another-tracker") == []
    connection.close()
    connection = store.connect(tmp_path)
    assert connection.execute("SELECT count(*) FROM price_details").fetchone()[0] == 1
    with connection:
        connection.execute("DELETE FROM items WHERE id = 'item'")
    assert connection.execute("SELECT count(*) FROM price_details").fetchone()[0] == 0
    connection.close()


def test_existing_version_eight_database_adds_price_details(tmp_path: Path) -> None:
    """Upgrade the deployed version without losing saved tracker data.

    Parameters
    ----------
    tmp_path : Path
        Isolated database directory.
    """
    connection = store.connect(tmp_path)
    with connection:
        connection.execute("DROP TABLE price_details")
        connection.execute("PRAGMA user_version = 8")
    connection.close()
    connection = store.connect(tmp_path)
    assert connection.execute("SELECT count(*) FROM price_details").fetchone()[0] == 0
    assert connection.execute("SELECT name FROM trackers").fetchone()[0] == "Groceries"
    connection.close()
