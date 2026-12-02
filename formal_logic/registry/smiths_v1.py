"""Recognize Smith's OCR headers, price suffixes, and marker rows."""

import re

SMITHS_HEADER = re.compile(r"SMITH(?:['’I])?S", re.IGNORECASE)
SMITHS_MARKERS = {"FV", "SC", "WT", "IM"}
SMITHS_AMOUNT = re.compile(
    r"(?:^|\s|(?<=:))\$?(\d{0,5}[.,]\d{2})" + r"(?:\s*[A-Z]|\s+5)?$", re.IGNORECASE
)


def follows_item(item_row: int, price_row: int, previous_text: str) -> bool:
    """Check whether a standalone price can use the pending item.

    Parameters
    ----------
    item_row : int
        Grouped OCR row containing the pending item.
    price_row : int
        Grouped OCR row containing the standalone price.
    previous_text : str
        Grouped OCR text immediately before the price.

    Returns
    -------
    bool
        Whether only an optional FV marker separates the item and price.
    """
    return item_row >= 0 and (
        item_row == price_row - 1
        or (item_row == price_row - 2 and previous_text.upper() == "FV")
    )
