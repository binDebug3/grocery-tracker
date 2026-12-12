"""Verify offline catalog imports, name matching, and human corrections."""

from __future__ import annotations

import zipfile
from pathlib import Path

from grocery_tracker.data import catalog, import_grocery_catalog, store
from grocery_tracker.receipts.receipt_parser import parse_lines


def test_offline_import_matches_repaired_code_and_text(tmp_path: Path) -> None:
    """Index both downloads and require receipt text to corroborate a repair.

    Parameters
    ----------
    tmp_path : Path
        Isolated catalog directory.
    """
    off = tmp_path / "off.csv"
    off.write_text(
        "code\tproduct_name\tbrands\n"
        "038000331732\tRice Krispies Treats Halloween Mini Marshmallow Bars "
        "60 Count\tKellogg's\n"
    )
    usda = tmp_path / "usda.zip"
    with zipfile.ZipFile(usda, "w") as archive:
        archive.writestr(
            "release/food.csv",
            "fdc_id,description\n1,ENRICHED MACARONI PRODUCT ELBOWS\n",
        )
        archive.writestr(
            "release/branded_food.csv",
            "fdc_id,gtin_upc,brand_name,package_weight\n"
            "1,078742209975,GREAT VALUE,16 oz\n",
        )
    assert import_grocery_catalog.build_catalog(tmp_path, off, usda) == {
        "open_food_facts": 1,
        "usda": 1,
    }
    products = catalog.lookup_products(tmp_path, "038000331730")
    match = catalog.best_catalog_name("RKT HWN 60CT", "038000331730", products)
    assert match is not None
    assert match["name"] == "Rice Krispies Treats"
    assert catalog.best_catalog_name("DOG FOOD 60CT", "038000331730", products) is None
    pasta = catalog.best_catalog_name(
        "GV ELBOW 16",
        "078742209970",
        catalog.lookup_products(tmp_path, "078742209970"),
    )
    assert pasta is not None
    assert pasta["source"] == "usda"
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/receipt.jpg", None)
        store.save_ocr_result(
            connection,
            receipt_id,
            "rapidocr",
            "test",
            [
                {"text": "Walmart"},
                {"text": "GV ELBOW 16 078742209970 F 1.24"},
                {"text": "TOTAL 1.24"},
            ],
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert receipt["suggestions"]["items"][0]["name"] == "Macaroni Elbows"


def test_remembered_name_outranks_local_catalog(tmp_path: Path) -> None:
    """Use the user's approved name for the same store and code next time.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt directory.
    """
    off = tmp_path / "off.csv"
    off.write_text(
        "code\tproduct_name\n"
        "038000331732\tRice Krispies Treats Halloween Mini Marshmallow Bars\n"
    )
    import_grocery_catalog.build_catalog(tmp_path, off, None)
    with store.connect(tmp_path) as connection:
        first = store.create_receipt(connection, "images/first.jpg", None)
        store.save_review(
            connection,
            first,
            {
                "merchant": "Walmart",
                "items": [
                    {
                        "raw_name": "RKT HWN 60CT",
                        "item_code": "038000331730",
                        "name": "Halloween treats",
                        "remember_name": True,
                        "category": "Snacks & sweets",
                        "price_cents": 1088,
                    },
                ],
            },
        )
        second = store.create_receipt(connection, "images/second.jpg", None)
        store.save_ocr_result(
            connection,
            second,
            "rapidocr",
            "test",
            [
                {"text": "Walmart"},
                {"text": "RKT HWN 60CT 038000331730 F 10.88"},
                {"text": "TOTAL 10.88"},
            ],
        )
        receipt = store.get_receipt(connection, second)
    assert receipt is not None
    item = receipt["suggestions"]["items"][0]
    assert item["name"] == "Halloween treats"
    assert item["name_source"] == "remembered"
    assert item["category"] == "Snacks & sweets"


def test_failed_import_preserves_previous_snapshot(tmp_path: Path) -> None:
    """Keep a working catalog when a replacement download is malformed.

    Parameters
    ----------
    tmp_path : Path
        Isolated catalog directory.
    """
    off = tmp_path / "off.csv"
    off.write_text("code\tproduct_name\n038000331732\tRice Krispies Treats\n")
    import_grocery_catalog.build_catalog(tmp_path, off, None)
    off.write_text("wrong,columns\n1,2\n")
    import pytest

    with pytest.raises(ValueError):
        import_grocery_catalog.build_catalog(tmp_path, off, None)
    assert catalog.lookup_products(tmp_path, "038000331732")[0]["name"] == (
        "Rice Krispies Treats"
    )


def test_offline_suggestions_preserve_specific_receipt_names() -> None:
    """Keep bell peppers and expose weaker catalog names for review."""
    peppers = {
        "code": "0626074040027",
        "source": "open_food_facts",
        "name": "Peppers",
    }
    assert catalog.catalog_candidate("BELL PEPPERS", "626074040020", [peppers]) is None
    beef = {
        "code": "0078742123103",
        "source": "open_food_facts",
        "name": "Ground beef",
    }
    candidate = catalog.catalog_candidate("1LB 73 GB R", "078742123100", [beef])
    assert candidate is not None
    assert candidate["name"] == "Ground beef"
    assert catalog.best_catalog_name("1LB 73 GB R", "078742123100", [beef]) is None
    carrots = {
        "code": "0033383666044",
        "source": "open_food_facts",
        "name": "Baby Carrots",
    }
    assert catalog.best_catalog_name("BABY CARR0TS", "033383666040", [carrots])


def test_item_code_with_attached_tax_marker() -> None:
    """Extract a barcode when the receipt appends F without a space."""
    result = parse_lines(
        [
            {"text": "Walmart"},
            {"text": "PKG SALAD 681131329460F 1.97"},
            {"text": "TOTAL 1.97"},
        ]
    )
    assert result["items"][0]["item_code"] == "681131329460"
    assert result["items"][0]["raw_name"] == "PKG SALAD"


def test_review_exposes_weak_candidate_without_replacing_name(tmp_path: Path) -> None:
    """Offer a one-tap suggestion when a repaired code has partial text support.

    Parameters
    ----------
    tmp_path : Path
        Isolated receipt and catalog directory.
    """
    off = tmp_path / "off.csv"
    off.write_text("code\tproduct_name\n0078742123103\tGround beef\n")
    import_grocery_catalog.build_catalog(tmp_path, off, None)
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/receipt.jpg", None)
        store.save_ocr_result(
            connection,
            receipt_id,
            "rapidocr",
            "test",
            [
                {"text": "Walmart"},
                {"text": "1LB 73 GB R 078742123100 F 5.94"},
                {"text": "TOTAL 5.94"},
            ],
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    item = receipt["suggestions"]["items"][0]
    assert item["name"] == "1LB 73 GB R"
    assert item["catalog_candidate"]["name"] == "Ground beef"


def test_clear_receipt_abbreviations_expand_without_category_guess() -> None:
    """Use short names for clear edits from the submitted receipt."""
    assert catalog.readable_printed_name("BNLS CK BRST") == "Chicken breasts"
    assert catalog.readable_printed_name("GV BRANFLAKE 073/42122110") == ("Bran flakes")
    assert catalog.readable_printed_name("GVC0RNSTARCH") == "Cornstarch"
    assert catalog.readable_printed_name("GH ULT FUDGE") is None
    assert (
        catalog.short_name(
            {"name": "Hillshire Farm Black Forest Ham", "brand": "Hillshire Farm"}
        )
        == "Black Forest Ham"
    )
