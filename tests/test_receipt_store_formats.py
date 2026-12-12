"""Verify receipt layouts for Walmart, Ream’s, and Costco."""

from __future__ import annotations

from pathlib import Path

from grocery_tracker.data import store
from grocery_tracker.receipts.receipt_parser import parse_lines


def test_ocr_suggestions_join_walmart_item_rows() -> None:
    """Pair separated item names and prices using OCR positions."""

    def line(text: str, x: int, y: int, confidence: float = 0.98) -> dict[str, object]:
        """Build one positioned OCR line.

        Parameters
        ----------
        text : str
            Recognized text.
        x : int
            Horizontal position.
        y : int
            Vertical position.
        confidence : float
            OCR score for the text box.

        Returns
        -------
        dict[str, object]
            Text and a four-point box.
        """
        return {
            "text": text,
            "confidence": confidence,
            "box": [[x, y], [x + 20, y], [x + 20, y + 8], [x, y + 8]],
        }

    suggestions = parse_lines(
        [
            line("Give us feedback @ survey.walmart.com", 10, 0),
            line("Walmart", 10, 40),
            line("1206 N CANYON CREEK PKWY", 10, 80),
            line("SPANISH FORK UT 84660", 10, 120),
            line("GV ELBOW 16", 10, 200),
            line("078742209970 F", 130, 200),
            line("1.36", 300, 200),
            line("GV CK SHP16Z", 10, 255),
            line("3.58", 300, 255, 0.72),
            line("ZUCCHINI", 10, 310),
            line("000000040670 F", 130, 310),
            line("0.78 1b. @ 1.00 1b. / 1.52", 10, 365),
            line("1.19", 300, 365),
            line("SUBTOTAL", 10, 420),
            line("6.13", 300, 420),
            line("TOTAL", 10, 475),
            line("6.29", 300, 475),
        ]
    )
    assert suggestions["merchant"] == "Walmart"
    assert suggestions["street"] == "1206 N CANYON CREEK PKWY"
    assert suggestions["city"] == "SPANISH FORK"
    assert suggestions["total_cents"] == 629
    assert [item["name"] for item in suggestions["items"]] == [
        "GV ELBOW 16",
        "GV CK SHP16Z",
        "ZUCCHINI",
    ]
    assert suggestions["items"][-1]["quantity"] == "0.78"
    assert suggestions["items"][-1]["unit"] == "lb"
    assert suggestions["items"][0]["ocr_confidence"] == 0.98
    assert suggestions["items"][1]["ocr_confidence"] == 0.72
    assert suggestions["items"][0]["item_code"] == "078742209970"
    assert suggestions["items"][1]["item_code"] == ""
    assert suggestions["items"][2]["item_code"] == "000000040670"


def test_reams_ocr_suggestions_reconcile_split_receipt_rows() -> None:
    """Recover flagged prices, codes, weights, and separately read totals."""
    lines = [
        {"text": text, "confidence": 0.9}
        for text in """
Springyille
Market
REAMS SPRINGVILLE
759 EAST 400 SOUTH
SPRINGVILLE, UT 84663
Grocery
DILL PICKLES
3.19 TF
3680059803
WHITE VINEGAR
1.89 TF
3680050219
GRAHAM CEREAL
5.89 TF
4240038989
Produce
HONEYCRISP APPLES
3.47 TF
3283
1.941b @ 1.79 /1b
BANANA
1.64 TF
64312604011 2.371b @.69 /1b
BABY CARROTS
2.99 TF
19830602528
CUCUMBER HOT HOUSE
4.98 TF
81642601033
202.49
4.49 TF
LIVING LETTUCE
85001838538
LIMES
.78 TF
4048
20.39
SQUASH ZUCCHINI
1.10 TF
4067
1.861b 0 .59 /1b
General Merchandise- HR
9V BATTERIES
11.99 T
3980003678
SUBTOTAL 13
42.41
TAX
1.78
TOTAL
44.19
DUE
44.19
""".strip().splitlines()
    ]
    suggestions = parse_lines(lines)
    assert suggestions["merchant"] == "REAMS SPRINGVILLE"
    assert suggestions["street"] == "759 EAST 400 SOUTH"
    assert suggestions["purchased_at"] == ""
    assert suggestions["subtotal_cents"] == 4241
    assert suggestions["tax_cents"] == 178
    assert suggestions["total_cents"] == 4419
    items = suggestions["items"]
    assert [item["price_cents"] for item in items] == [
        319,
        189,
        589,
        347,
        164,
        299,
        498,
        449,
        78,
        110,
        1199,
    ]
    assert items[7]["raw_name"] == "LIVING LETTUCE"
    assert items[7]["source_text"] == ["4.49 TF", "LIVING LETTUCE", "85001838538"]
    assert items[8]["raw_name"] == "LIMES"
    assert items[8]["item_code"] == "4048"
    assert [
        (item["quantity"], item["unit"]) for item in items if item["unit"] == "lb"
    ] == [("1.94", "lb"), ("2.37", "lb"), ("1.86", "lb")]

    # The same structure can be recovered without a Reams merchant header.
    lines[:3] = [{"text": "SAMPLE MARKET", "confidence": 0.9}]
    other_store = parse_lines(lines)
    assert other_store["merchant"] == "SAMPLE MARKET"
    assert [item["price_cents"] for item in other_store["items"]] == [
        item["price_cents"] for item in items
    ]

    # Matching summary arithmetic alone does not validate a wrong item price.
    next(line for line in lines if line["text"] == "3.19 TF")["text"] = "3.29 TF"
    unmatched = parse_lines(lines)
    assert not any(item["price_cents"] == 329 for item in unmatched["items"])
    assert all(item["unit"] != "lb" for item in unmatched["items"])


def test_costco_checkout_saves_short_codes(tmp_path: Path) -> None:
    """Keep Costco codes and count the printed purchase tax once.

    Parameters
    ----------
    tmp_path : Path
        Isolated temporary data directory.
    """
    texts = [
        "COSTCO",
        "WHOLESALE",
        "Spanish Fork #1118",
        "273 East 1000 North",
        "Spanish Fork, UT 84660",
        "SELF-CHECKOUT",
        "87745 ROTISSERIE 4.99 A",
        "E 990551 BASIL PESTO",
        "9.99 E",
        "E 4.69 E",
        "1801 MANDARINS",
        "E 1909722 AP MUFFIN 6.99 E",
        "E 1627770 CLASSIC BLUE 19.89 E",
        "SUBTOTAL 46.55",
        "TAX 1.62",
        "**** TOTAL",
        "48. 17",
        "AMOUNT: $48.17",
        "A 7.45% TAX 0.37",
        "E 3.00% TAX 1.25",
        "TOTAL TAX 1.62",
        "TOTAL NUMBER OF ITEMS SOLD - 5",
        "10/16/2026 09:45 1118 203 15 703",
    ]
    parsed = parse_lines([{"text": value} for value in texts])
    assert parsed["merchant"] == "Costco"
    assert parsed["street"] == "273 East 1000 North"
    assert parsed["purchased_at"] == "2026-10-16"
    assert parsed["subtotal_cents"] == 4655
    assert parsed["tax_cents"] == 162
    assert parsed["total_cents"] == 4817
    items = parsed["items"]
    parsed_item_details = [
        (item["item_code"], item["name"], item["price_cents"])
        for item in parsed["items"]
    ]
    assert parsed_item_details == [
        ("87745", "ROTISSERIE", 499),
        ("990551", "BASIL PESTO", 999),
        ("1801", "MANDARINS", 469),
        ("1909722", "AP MUFFIN", 699),
        ("1627770", "CLASSIC BLUE", 1989),
    ]
    assert items[1]["source_text"] == ["E 990551 BASIL PESTO", "9.99 E"]
    with store.connect(tmp_path) as connection:
        receipt_id = store.create_receipt(connection, "images/shop.jpg", None)
        assert store.save_review(connection, receipt_id, parsed)
        receipt = store.get_receipt(connection, receipt_id)
        assert receipt is not None
        assert [item["item_code"] for item in receipt["items"]] == [
            item["item_code"] for item in items
        ]


def test_costco_tilted_rows_preserve_missing_prices_for_review() -> None:
    """Read detached prices above their labels on a tilted Costco receipt."""
    texts = [
        "COSTCO WHOLESALE",
        "1909722 AP MUFFIN",
        "19.89 E",
        "1627770 CLASSIC BLUE",
        "26.88",
        "SUBTOTAL",
        "0.81",
        "TRX",
        "27.69",
        "TOTAL",
    ]
    parsed = parse_lines([{"text": text} for text in texts])
    assert [item["price_cents"] for item in parsed["items"]] == [None, 1989]
    assert parsed["subtotal_cents"] == 2688
    assert parsed["tax_cents"] == 81
    assert parsed["total_cents"] == 2769
