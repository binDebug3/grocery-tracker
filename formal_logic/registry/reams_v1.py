"""Recognize Ream's header and reconcile fragmented receipt blocks."""

import re
from collections.abc import Iterable

HEADER = re.compile(r"REAMS[’']? SPRINGVILLE", re.IGNORECASE)
SPLIT_PRICE = re.compile(r"(\d{0,5}[.,]\d{2})\s+TF?", re.IGNORECASE)
SPLIT_CODE = re.compile(r"(\d{4}|\d{10,14})(?:\s+(.+))?")
SPLIT_WEIGHT = re.compile(
    r"(\d+[.,]\d+)\s*[l1]b\s*(?:@|0)\s*"
    r"\d{0,5}[.,]\d{2}\s*/[l1]b",
    re.IGNORECASE,
)
SPLIT_SUMMARY = re.compile(
    r"^SUBTOTAL(?: +\d+)?[ \n]+(\d{0,5}[.,]\d{2})\n"
    r"TAX[ \n]+(\d{0,5}[.,]\d{2})\n"
    r"TOTAL[ \n]+(\d{0,5}[.,]\d{2})$",
    re.IGNORECASE | re.MULTILINE,
)


def reconciles(subtotal: int, tax: int, total: int, item_prices: Iterable[int]) -> bool:
    """Check whether the printed summary supports split-row recovery.

    Parameters
    ----------
    subtotal : int
        Printed subtotal in cents.
    tax : int
        Printed tax in cents.
    total : int
        Printed total in cents.
    item_prices : Iterable[int]
        Recovered line prices in cents.

    Returns
    -------
    bool
        Whether both the recovered items and the summary reconcile.
    """
    return subtotal + tax == total and sum(item_prices) == subtotal


def split_item(
    first: str, second: str, code_row: str, following: str = ""
) -> tuple[str, str, int, str | None] | None:
    """Recognize an item from adjacent OCR fragments.

    Parameters
    ----------
    first, second : str
        The two fragments immediately before the candidate code.
    code_row : str
        Candidate code, optionally followed by weight detail.
    following : str, optional
        Fragment immediately after the code.

    Returns
    -------
    tuple[str, str, int, str or None] or None
        Item name, code, price in cents, and optional weight in pounds.
    """
    code = SPLIT_CODE.fullmatch(code_row)
    if code is None:
        return None
    weight = SPLIT_WEIGHT.fullmatch(code[2] or following)
    if code[2] and weight is None:
        return None
    first_price = SPLIT_PRICE.fullmatch(first)
    second_price = SPLIT_PRICE.fullmatch(second)
    if bool(first_price) == bool(second_price):
        return None
    name = second if first_price else first
    price = first_price or second_price
    if price is None or not re.search(r"[A-Za-z]", name):
        return None
    cents = int(re.sub(r"[.,]", "", price[1]))
    return name, code[1], cents, weight[1].replace(",", ".") if weight else None
