"""Verify Smith’s receipt parsing and recovery."""

from __future__ import annotations

from pathlib import Path

import pytest

from grocery_tracker.data import item_rules, store
from grocery_tracker.receipts.receipt_parser import parse_lines


def test_smiths_ocr_replays_reported_receipt(tmp_path: Path) -> None:
    """Recover the printed balance, address, and eighteen purchase rows.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    source = """
Smithis
FRESH
FOR
EVERYONE.
350 North Freedom BIvd.
TOT RCE NDL
FV
3.99 B
GM CHEX CEREAL
4.99 B
CHEERIOS APL CINM
4.99 B
SC
YOU SAVED
1.00
LACHY BN SPR
1.69 B
SMITH RF MILK
2.39 B
KRO GRND BF
7.29 B
KRO GRND BF
7.29 B
2.89 (2.90) 1b @ 0.55 /1b
WT
DOLÉ BANANAS
1.59 B
2.65 (2.66) 1b @ 3.29 /1b
IM
APPLES HONEYCRISP FV
8.72 5
DRIS RASPBRY
FV
3.49 B
BFR DONUTS
5.00 B
SC
YOU SAVED
1.99
STO CRT BABY ORGNCFV
1.93 5
KRO PEPPERS TRI
3.99 B
CUCUMBERS
0.79 B
0.85 (1.03) 1b @ 2.19 /1b
WT
BROCCOLI
1.86
KRO PEANUTS
FV
2.29
BLK FRST HM SLCD
4.49
FRANZ BAGELS
FV
5.29
TAX
2.16
**** BALANCE
74.29
Provo UT 84601
CHANGE
0.00
TOTAL NUMBER OF ITENS SOLD
18
FreshValues Savings
$2.99
Total Savings (3 Percent)
2.99
09/11/26 02:39pm 136 515 110 999999515
""".strip().splitlines()
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/smiths.jpg", None)
        store.save_ocr_result(
            connection, receipt_id, "rapidocr", "1", [{"text": text} for text in source]
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    suggestions = receipt["suggestions"]
    assert suggestions["merchant"] == "Smith's"
    assert suggestions["street"] == "350 North Freedom Blvd."
    assert suggestions["city"] == "Provo"
    assert suggestions["total_cents"] == 7429
    assert suggestions["tax_cents"] == 216
    assert len(suggestions["items"]) == 18
    carrot = next(
        item for item in suggestions["items"] if "CRT BABY" in item["raw_name"]
    )
    assert carrot["name"] == "Organic baby carrots"
    assert carrot["price_cents"] == 193
    assert carrot["source_text"] == ["STO CRT BABY ORGNCFV", "1.93 5"]
    assert sum(item["price_cents"] for item in suggestions["items"]) == 7207


def test_smiths_recovery_keeps_order_prices_and_learned_categories(
    tmp_path: Path,
) -> None:
    """Recover Smith's labels with damaged amounts and normalized memory.

    Parameters
    ----------
    tmp_path : pathlib.Path
        Isolated database directory.
    """
    rows = [
        "Smith's",
        "PRSL GNOCCHI",
        "1.99 B",
        "SMITH RF MILK",
        "2.49 8",
        "UT",
        "ZUCCHINI",
        "1.61 B",
        "CELERY 14998",
        "KRO PEPPERS TRI",
        "3.9",
        "B",
        "BARS BCON",
        "FV",
        "398",
        "KRO CARROTS",
        "2.29",
        "TAX",
        "0.20",
        "**** BALANCE",
        "15.75",
    ]
    with store.connect(tmp_path) as connection:
        tracker = store.DEFAULT_TRACKER
        connection.execute(
            "INSERT INTO item_categories VALUES (?, ?, ?, ?)",
            (tracker, "smith's", "text:wt zucchini", "Vegetables"),
        )
        for name, category in (
            ("SMITH RF MILK", "Dairy"),
            ("KRO PEPPERS TRI FV", "Vegetables"),
            ("CARROTS", "Vegetables"),
        ):
            item_rules.remember_item_category(
                connection, tracker, "Smiths", name, None, category
            )
        receipt_id = store.create_receipt(connection, "images/smiths.jpg", None)
        store.save_ocr_result(
            connection, receipt_id, "rapidocr", "1", [{"text": text} for text in rows]
        )
        receipt = store.get_receipt(connection, receipt_id)
    assert receipt is not None
    assert [
        (item["raw_name"], item["price_cents"], item["category"])
        for item in receipt["suggestions"]["items"]
    ] == [
        ("PRSL GNOCCHI", 199, "Uncategorized"),
        ("SMITH RF MILK", 249, "Dairy"),
        ("UT ZUCCHINI", 161, "Vegetables"),
        ("CELERY", None, "Uncategorized"),
        ("KRO PEPPERS TRI", None, "Vegetables"),
        ("BARS BCON FV", None, "Uncategorized"),
        ("KRO CARROTS", 229, "Vegetables"),
    ]


@pytest.mark.parametrize(
    "discount_rows",
    [
        ["UHC Tix 80 Msg 0.01-"],
        ["UHC Tix 80 Msg", "-.01"],
    ],
)
def test_smiths_one_cent_uhc_discount(discount_rows: list[str]) -> None:
    """Apply a printed penny discount while retaining its OCR evidence.

    Parameters
    ----------
    discount_rows : list of str
        Combined or split OCR rows for the printed Smith's discount.
    """
    rows = ["Smith's", "MILK 2.49 B", *discount_rows, "TOTAL 2.48"]
    parsed = parse_lines([{"text": text} for text in rows])
    assert parsed["total_cents"] == 248
    assert len(parsed["items"]) == 1
    item = parsed["items"][0]
    assert item["price_cents"] == 248
    assert item["source_text"] == ["MILK 2.49 B", *discount_rows]
