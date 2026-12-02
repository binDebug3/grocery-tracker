"""Declare Ream's Springville merchant, split item, and subtotal formats."""

from .shared_v1 import MONEY, Format

NAME = r"(?P<item_name>[A-Z][A-Z0-9 .&'-]*?)"
PRICE = rf"(?P<price>{MONEY})\s+TF?"
CODE = r"(?P<item_code>\d{4}|\d{10,14})"
WEIGHT = (
    rf"(?P<quantity>\d+[.,]\d+)\s*(?P<unit>[L1]B)\s*"
    rf"[@0]\s*(?P<rate>{MONEY})\s*/[L1]B"
)

FORMATS = (
    Format(
        "merchant", (r"(?P<merchant>REAMS[’']? SPRINGVILLE)",), ("REAMS SPRINGVILLE",)
    ),
    Format("item", (NAME, PRICE, CODE), ("DILL PICKLES", "3.19 TF", "3680059803")),
    Format("item", (PRICE, NAME, CODE), ("4.49 TF", "LIVING LETTUCE", "85001838538")),
    Format(
        "item",
        (NAME, PRICE, rf"{CODE}\s+{WEIGHT}"),
        ("BANANA", "1.64 TF", "64312604011 2.371b @.69 /1b"),
    ),
    Format(
        "item",
        (NAME, PRICE, CODE, WEIGHT),
        ("HONEYCRISP APPLES", "3.47 TF", "3283", "1.941b @ 1.79 /1b"),
    ),
    Format(
        "subtotal",
        (r"SUBTOTAL\s+(?P<item_count>\d+)", rf"(?P<subtotal>{MONEY})"),
        ("SUBTOTAL 13", "42.41"),
    ),
)

CONSTRAINTS = (
    "Use each flagged price fragment at most once.",
    "Check the sum of recovered prices against the printed subtotal.",
    "A standalone DUE label does not identify the purchase total.",
)
