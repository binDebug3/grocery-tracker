"""Recognize coded items with wrapped quantity and price rows."""

import re

QUANTITY_DETAIL = re.compile(
    r"(\d+)\s+AT\s+\d+\s+FOR\s+\$?\d{0,5}[.,]\d{2}",
    re.IGNORECASE,
)

SAVINGS = re.compile(r"\b(?:SAVINGS|YOU\s+SAVED)\b", re.IGNORECASE)


def follows_coded_item(code: str, item_row: int, detail_row: int) -> bool:
    """Check whether a continuation follows a coded item directly.

    Parameters
    ----------
    code : str
        Code from the pending item row.
    item_row : int
        Grouped OCR row containing the pending item.
    detail_row : int
        Grouped OCR row containing the continuation.

    Returns
    -------
    bool
        Whether the continuation can use the coded item.
    """
    return bool(code) and 0 <= item_row == detail_row - 1


def wrapped_quantity(
    code: str, item_row: int, detail_row: int, text: str
) -> tuple[int, int] | None:
    """Extract a wrapped quantity and its extended line price.

    Parameters
    ----------
    code : str
        Code from the pending item.
    item_row : int
        Grouped OCR row containing the pending item.
    detail_row : int
        Grouped OCR row containing the detail.
    text : str
        OCR text containing the quantity detail and trailing price.

    Returns
    -------
    tuple[int, int] or None
        Quantity and extended price in cents when the row can be joined.
    """
    detail, _, price = text.strip().rpartition(" ")
    match = QUANTITY_DETAIL.fullmatch(detail.rstrip())
    if (
        not follows_coded_item(code, item_row, detail_row)
        or match is None
        or not re.fullmatch(r"\$?\d{0,5}[.,]\d{2}", price)
    ):
        return None
    return int(match[1]), int(re.sub(r"[$.,]", "", price))
