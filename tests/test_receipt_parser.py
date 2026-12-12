"""Verify OCR receipt parsing and item recovery."""

from __future__ import annotations

import pytest

from grocery_tracker.receipts.receipt_parser import parse_lines


def test_ocr_suggestions_skip_ambiguous_payment_lines() -> None:
    """Keep payment metadata out of proposed purchases."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in [
                "MARKET",
                "CARD 1234",
                "MILK 2.39",
                "TOTAL 2.39",
                "VISA 2.39",
                "CHANGE 0.00",
            ]
        ]
    )
    assert len(suggestions["items"]) == 1
    assert suggestions["items"][0]["name"] == "MILK"


def test_ocr_surfaces_named_items_with_unreadable_prices() -> None:
    """Preserve named coded products even when price lines are unusable."""
    suggestions = parse_lines(
        [
            {"text": "MARKET"},
            {"text": "COHO SALMON"},
            {"text": "194346122120 F"},
            {"text": ".87 R"},
            {"text": "CHICKEN BREAST 261638000000 F 2.91"},
            {"text": "BUBBAGEL"},
            {"text": "039217118140 F"},
            {"text": "GREAT VALUE"},
            {"text": "643126040110F"},
            {"text": "SUBTOTAL 11.78"},
        ]
    )
    assert [
        (item["raw_name"], item["price_cents"]) for item in suggestions["items"]
    ] == [
        ("COHO SALMON", None),
        ("CHICKEN BREAST", 291),
        ("BUBBAGEL", None),
    ]
    assert suggestions["items"][0]["source_rows"] == [1, 2]
    assert suggestions["items"][1]["source_text"] == [
        "CHICKEN BREAST 261638000000 F 2.91"
    ]


def test_ocr_keeps_multiline_missing_items_in_receipt_order() -> None:
    """Keep unpriced named code pairs between their priced neighbors."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in [
                "MARKET",
                "HAM 3.97 R",
                "COHO SALMON",
                "194346122120 F",
                ".87 R",
                "CHICKEN BREAST 2.91 R",
                "BUBBAGEL",
                "039217118140 F",
                "MILK 1.92 R",
                "SUBTOTAL 8.80",
            ]
        ]
    )
    assert [item["raw_name"] for item in suggestions["items"]] == [
        "HAM",
        "COHO SALMON",
        "CHICKEN BREAST",
        "BUBBAGEL",
        "MILK",
    ]


def test_ocr_suggestions_handle_offset_summary_and_directional_address() -> None:
    """Read a receipt whose summary amounts appear above their labels."""

    def line(text: str, x: int, y: int) -> dict[str, object]:
        """Build a positioned OCR result.

        Parameters
        ----------
        text : str
            Recognized text.
        x : int
            Left edge.
        y : int
            Top edge.

        Returns
        -------
        dict[str, object]
            Text and four-point box.
        """
        return {
            "text": text,
            "box": [[x, y], [x + 20, y], [x + 20, y + 12], [x, y + 12]],
        }

    suggestions = parse_lines(
        [
            line("Waimart", 1779, 0),
            line("Neighborhood Market", 1747, 93),
            line("898 S 2550 E", 1906, 238),
            line("SPANISH F0RK UT 84660", 1723, 313),
            line("BANANAS", 1488, 3449),
            line("1.41 R", 2600, 3511),
            line("108.79", 2618, 3598),
            line("SUBTOTAL", 2182, 3638),
            line("1.20", 2682, 3654),
            line("7.4500 %", 2178, 3704),
            line("2.72", 2672, 3715),
            line("TAX1", 1920, 3735),
            line("3.0000 %", 2169, 3768),
            line("112.71", 2598, 3780),
            line("TAX2", 1920, 3805),
            line("TOTAL", 2284, 3827),
            line("112.71", 2590, 3834),
        ]
    )
    assert suggestions["street"] == "898 S 2550 E"
    assert suggestions["city"] == "SPANISH FORK"
    assert suggestions["state"] == "UT"
    assert suggestions["zip_code"] == "84660"
    assert suggestions["subtotal_cents"] == 10879
    assert suggestions["tax_cents"] == 392
    assert suggestions["total_cents"] == 11271


def test_receipt_parser_combines_quantity_rows_and_skips_savings() -> None:
    """Treat a quantity detail as part of the preceding coded purchase."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in (
                "WALMART",
                "CUCUMBER 000000004062",
                "2 at 1 for 0.98 1.96",
                "SC YOU SAVED 1.00",
                "SUBTOTAL 1.96",
                "TAX 0.10",
                "TOTAL 2.06",
                "FRESHVALUES SAVINGS 1.78",
                "TOTAL TAVINGS (3 PERCENT) 1.78",
            )
        ]
    )
    (item,) = suggestions["items"]
    assert item["raw_name"] == "CUCUMBER"
    assert item["item_code"] == "000000004062"
    assert item["quantity"] == "2"
    assert item["price_cents"] == 196
    assert item["source_rows"] == [1, 2]
    assert suggestions["total_cents"] == 206


@pytest.mark.parametrize("has_alternative", [True, False])
def test_receipt_parser_rechecks_total_below_item_sum(has_alternative: bool) -> None:
    """Recover a supported printed total and leave an unresolved mismatch.

    Parameters
    ----------
    has_alternative : bool
        Whether the OCR also includes a viable printed total on a split line.
    """
    texts = ["MARKET", "MILK 5.00", "SUBTOTAL 5.00", "TAX 0.25", "TOTAL 1.00"]
    if has_alternative:
        texts.extend(["GRAND TOTAL", "5.25"])
    suggestions = parse_lines([{"text": text} for text in texts])
    assert suggestions["total_cents"] == (525 if has_alternative else 100)


def test_ocr_recovers_wrapped_header_and_standalone_item_price() -> None:
    """Read split address fields and keep a coded item with a sub-dollar price."""
    suggestions = parse_lines(
        [
            {"text": text}
            for text in (
                "SMITH’S",
                "123 W",
                "400 N",
                "SAMPLE CITY",
                "UT 84000",
                "CARROTS 000000004094",
                ".89 F",
                "GROCERIES 72.01",
                "BABY CARROTS 012345678910",
                "TOTAL:$74.18",
            )
        ]
    )
    assert suggestions["street"] == "123 W 400 N"
    assert suggestions["city"] == "SAMPLE CITY"
    assert suggestions["zip_code"] == "84000"
    assert suggestions["total_cents"] == 7418
    assert [
        (item["raw_name"], item["price_cents"]) for item in suggestions["items"]
    ] == [
        ("CARROTS", 89),
        ("GROCERIES", 7201),
        ("BABY CARROTS", None),
    ]
    assert suggestions["items"][2]["needs_price"]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (["APPLES 1.25 LBS @ $2.99 / LB 3.74"], ("1.25", "lb", 374)),
        (["APPLES", "0,50 kg @ $8.00/kg 4.00"], ("0.50", "kg", 400)),
        (["APPLES", "0.50 kg @ $8.00/kg", "4.00"], ("0.50", "kg", 400)),
        (["APPLES 4.00", "0.50 kg @ $8.00/kg"], ("0.50", "kg", 400)),
        (["APPLES 0.05 kg @ $8.00/kg 4.00"], ("", "kg", 400)),
    ],
)
def test_ocr_weight_and_rate_agree_with_line_price(
    rows: list[str], expected: tuple[str, str, int]
) -> None:
    """Recover supported weights and leave mismatches available for review.

    Parameters
    ----------
    rows : list[str]
        Printed fragments for the same produce line.
    expected : tuple[str, str, int]
        Expected quantity, unit, and printed cents.
    """
    receipt = parse_lines([{"text": text} for text in ["MARKET", *rows, "TOTAL 4.00"]])
    (item,) = receipt["items"]
    assert item["name"] == "APPLES"
    assert (item["quantity"], item["unit"], item["price_cents"]) == expected


def test_receipt_batch_price_and_payment_regressions() -> None:
    """Reconcile detached prices and exclude damaged payment labels."""
    walmart = parse_lines(
        [
            {"text": row}
            for row in (
                "Walmart",
                "5.72",
                "COOKIES 072830081050 F",
                "1.97",
                "MILK 078742352010 F",
                "2.50",
                "POPCORN 028400637690 F",
                "APPLE 847473001110 F",
                "2.02 1b. @ 1.00 1b. / 1.88 3.80",
                "13.99",
                "SUBTOTAL",
                "TAX",
                "0.42",
                "TOTAL",
                "14.41",
            )
        ]
    )
    assert [item["price_cents"] for item in walmart["items"]] == [572, 197, 250, 380]
    assert walmart["items"][0]["source_text"] == ["5.72", "COOKIES 072830081050 F"]

    costco = parse_lines(
        [
            {"text": row}
            for row in (
                "COSTCO",
                "20.99 A",
                "6262016 BATH TISSUE",
                "8.99 E",
                "E",
                "41114 BUTTER",
                "13.99 E",
                "E",
                "1440704 PIZZA",
                "43.97",
                "SUBTOTAL",
                "TAX",
                "2.25",
                "TOTAL",
                "46.22",
            )
        ]
    )
    assert [item["price_cents"] for item in costco["items"]] == [2099, 899, 1399]
    assert costco["subtotal_cents"] == 4397

    smiths = parse_lines(
        [
            {"text": row}
            for row in (
                "Smiths",
                "BEANS 1.00 B",
                "TAX",
                "0.03",
                "ALA ***",
                "1.03",
                "REF#:013304 TOTAL: 1.03",
                "USIA",
                "1.03",
                "CHANGE",
                "0.00",
            )
        ]
    )
    assert [item["raw_name"] for item in smiths["items"]] == ["BEANS"]
    assert smiths["total_cents"] == 103
