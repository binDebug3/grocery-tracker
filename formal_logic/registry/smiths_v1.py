"""Declare Smith's header, item, and marked balance formats."""

from .shared_v1 import CODE, MONEY, Format

NAME = r"(?P<item_name>[A-Z][A-Z0-9 .&É'-]*?)"
PRICE = rf"(?P<price>{MONEY})(?:\s+[A-Z5])?"
BALANCE = r"\*{2,}\s*BALANCE"

FORMATS = (
    Format("merchant", (r"(?P<merchant>SMITH(?:['’I])?S)",), ("Smithis",)),
    Format("item", (rf"{NAME}\s+{PRICE}",), ("APPLES HONEYCRISP FV 8.72 5",)),
    Format(
        "date",
        (
            (
                r"(?P<date>\d{1,2}/\d{1,2}/\d{2,4})\s+"
                r"\d{1,2}:\d{2}(?:AM|PM)(?:\s+\d+)+"
            ),
        ),
        ("09/11/26 02:39pm 136 515 110 999999515",),
    ),
    Format("item", (rf"{NAME}\s+{CODE}", PRICE), ("CARROTS 000000004094", ".89 F")),
    Format("item", (NAME, PRICE), ("GM CHEX CEREAL", "4.99 B")),
    Format("item", (NAME, r"FV", PRICE), ("TOT RCE NDL", "FV", "3.99 B")),
    Format("total", (rf"{BALANCE}[: ]+?(?P<total>{MONEY})",), ("**** BALANCE 74.29",)),
    Format(
        "total", (rf"{BALANCE}:?", rf"(?P<total>{MONEY})"), ("**** BALANCE", "74.29")
    ),
)

CONSTRAINTS = (
    "Normalize recognized merchant spellings to Smith's.",
    "Skip standalone FV, SC, WT, and IM as item names.",
    "An intervening FV marker is allowed in the three-row item format.",
)
