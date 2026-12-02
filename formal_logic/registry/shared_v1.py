"""Declare receipt row shapes and text captures shared across stores."""

from typing import NamedTuple


class Format(NamedTuple):
    """Describe a record as one or more consecutive rows.

    Attributes
    ----------
    record : str
        Kind of field or record described by this format.
    rows : tuple[str, ...]
        One case-insensitive full-match regex per row. Named groups are
        output fields. Captures contain the original text.
    example : tuple[str, ...]
        Representative OCR rows in receipt order.
    """

    record: str
    rows: tuple[str, ...]
    example: tuple[str, ...]


MONEY = r"\$?\d{0,5}[.,]\d{2}"
DIRECTION = r"(?:N|S|E|W|NORTH|SOUTH|EAST|WEST)"
ROAD_SUFFIX = (
    r"(?:ST|STREET|AVE|AVENUE|RD|ROAD|BLVD|BOULEVARD|BIVD|DR|DRIVE|PKWY|PARKWAY)"
)
CITY = r"(?P<city>[A-Z0 .'-]+?)"
STATE_ZIP = r"(?P<state>[A-Z]{2})\s+(?P<zip_code>\d{5})(?:-\d{4})?"
TAX = r"(?:SALES\s+)?TAX"
TOTAL = r"(?:GRAND\s+)?TOTAL(?:\s+DUE)?"
CODE = r"(?P<item_code>\d{11,14})"

HEADER_FORMATS = (
    Format(
        "date",
        (
            (
                r"(?:DATE\s*:?\s*)?(?P<date>\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
                r"(?:\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s*(?:AM|PM))?)?"
            ),
        ),
        ("12/02/26 10:42 AM",),
    ),
    Format(
        "street",
        (rf"(?P<street>\d{{1,6}}\s+[A-Z0-9 .'-]+\s+{ROAD_SUFFIX}\.?)",),
        ("1206 N CANYON CREEK PKWY",),
    ),
    Format(
        "street",
        (rf"(?P<street>\d{{1,6}}\s+{DIRECTION}\s+\d{{1,6}}\s+{DIRECTION})",),
        ("898 S 2550 E",),
    ),
    Format(
        "street",
        (
            rf"(?P<street_start>\d{{1,6}}\s+{DIRECTION})",
            rf"(?P<street_end>\d{{1,6}}\s+{DIRECTION})",
        ),
        ("898 S", "2550 E"),
    ),
    Format(
        "locality",
        (rf"{CITY},?\s+{STATE_ZIP}",),
        ("SPRINGVILLE, UT 84663",),
    ),
    Format("locality", (CITY, STATE_ZIP), ("SPANISH F0RK", "UT 84660")),
)

SUMMARY_FORMATS = (
    Format("subtotal", (rf"SUBTOTAL[: ]+?(?P<subtotal>{MONEY})",), ("SUBTOTAL 42.41",)),
    Format(
        "subtotal", (r"SUBTOTAL:?", rf"(?P<subtotal>{MONEY})"), ("SUBTOTAL", "42.41")
    ),
    Format("tax", (rf"{TAX}[: ]+?(?P<tax>{MONEY})",), ("SALES TAX 1.78",)),
    Format("tax", (rf"{TAX}:?", rf"(?P<tax>{MONEY})"), ("TAX", "1.78")),
    Format("total", (rf"{TOTAL}[: ]+?(?P<total>{MONEY})",), ("TOTAL 44.19",)),
    Format("total", (rf"{TOTAL}:?", rf"(?P<total>{MONEY})"), ("TOTAL", "44.19")),
)

# These constraints refer to extracted values and receipt context.
CONSTRAINTS = (
    "The date must be a valid calendar date in month/day/year order.",
    "Join street_start and street_end with a space.",
    "Normalize an OCR zero to O within the city capture.",
    "Read monetary captures as integer cents and preserve leading zeroes in codes.",
    "Continuation rows must be adjacent and must remain within the same section.",
    "Recognize labeled summary, tender, and savings rows before matching item names.",
    "Tender, change, and savings amounts do not qualify as purchase totals.",
    "Sum separately labeled taxes without counting the same printed amount twice.",
    "Compare subtotal plus tax with total when all three are available.",
)
