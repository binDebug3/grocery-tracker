"""Declare Walmart merchant, purchase, and numbered tax row formats."""

from .shared_v1 import CODE, MONEY, Format

NAME = r"(?P<item_name>[A-Z][A-Z0-9 .&'-]*?)"
PRICE = rf"(?P<price>{MONEY})(?:\s+[A-Z])?"
CODE_FLAGS = rf"{CODE}(?:\s+F)?"

FORMATS = (
    Format("merchant", (r"(?P<merchant>WALMART)",), ("Walmart",)),
    Format("merchant", (r"(?P<merchant>WAIMART)",), ("Waimart",)),
    Format(
        "item",
        (rf"{NAME}\s+{CODE_FLAGS}\s+{PRICE}",),
        ("GV ELBOW 16 078742209970 F 1.36",),
    ),
    Format("item", (rf"{NAME}\s+{PRICE}",), ("GV CK SHP16Z 3.58",)),
    Format(
        "item", (rf"{NAME}\s+{CODE_FLAGS}", PRICE), ("CUCUMBER 000000004062", "1.96")
    ),
    Format(
        "item",
        (
            rf"{NAME}\s+{CODE_FLAGS}",
            rf"(?P<quantity>\d+)\s+AT\s+\d+\s+FOR\s+{MONEY}\s+{PRICE}",
        ),
        ("CUCUMBER 000000004062", "2 at 1 for 0.98 1.96"),
    ),
    Format(
        "item",
        (
            rf"{NAME}\s+{CODE_FLAGS}",
            (
                rf"(?P<quantity>\d+[.,]\d+)\s*(?P<unit>[L1]B)\.?\s*@\s*"
                rf"\d+[.,]\d+\s*[L1]B\.?\s*/\s*(?P<rate>{MONEY})\s+{PRICE}"
            ),
        ),
        ("ZUCCHINI 000000040670 F", "0.78 1b. @ 1.00 1b. / 1.52 1.19"),
    ),
    Format("tax", (r"TAX(?P<tax_number>\d+)", rf"(?P<tax>{MONEY})"), ("TAX1", "1.20")),
    Format("tax", (rf"TAX(?P<tax_number>\d+)\s+(?P<tax>{MONEY})",), ("TAX1 1.20",)),
)

CONSTRAINTS = (
    "Prefer a merchant row in the header over survey or feedback text.",
    "Treat WAIMART as an OCR alias, not a claim about printed spelling.",
    "For a wrapped quantity, the last amount is the extended price.",
    "Numbered tax labels and amounts can occupy separate columns.",
)
