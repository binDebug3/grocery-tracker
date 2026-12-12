"""Define OCR patterns and normalize amounts and weights."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

TOTAL_LABEL = re.compile(
    r"(?:(?:GRAND\s+)?TOTAL(?:\s+DUE)?|\*{2,}\s*BALANCE)[ :]*", re.IGNORECASE
)
COSTCO_HEADER = re.compile(r"COSTCO(?:\s+WHOLESALE)?", re.IGNORECASE)
COSTCO_ITEM = re.compile(
    r"(?:[^\W\d_]\s+)*(?P<code>\d{4,7})\s+(?P<name>.+)",
    re.IGNORECASE,
)
COSTCO_AMOUNT = re.compile(
    r"(?:^|\s|(?<=:))\$?(\d{0,5}[.,]\s*\d{2})\s*[A-Z]?$",
    re.IGNORECASE,
)
COSTCO_LEADING_MARKER = re.compile(r"[A-Z]\s+", re.IGNORECASE)
SMITHS_HEADER = re.compile(r"SMITH(?:['’I])?S", re.IGNORECASE)
SMITHS_MARKERS = {"FV", "SC", "WT", "IM"}
SMITHS_UHC_LABEL = re.compile(r"UHC\s+TIX\s+80\s+MSG\b", re.IGNORECASE)
SMITHS_DISCOUNT_AMOUNT = re.compile(
    r"\s*[\-−]?\s*\$?(0?[.,]\d{2})\s*[\-−]?\s*[A-Z]?\s*",
    re.IGNORECASE,
)
QUANTITY_DETAIL = re.compile(
    r"(\d+)\s+AT\s+\d+\s+FOR\s+\$?\d{0,5}[.,]\d{2}",
    re.IGNORECASE,
)
AMOUNT_PREFIX = r"(?:^|\s|(?<=:))\$?(\d{0,5}[.,]\d{2})"
AMOUNT = re.compile(AMOUNT_PREFIX + r"\s*[A-Z]?$", re.IGNORECASE)
SMITHS_AMOUNT = re.compile(AMOUNT_PREFIX + r"(?:\s*[A-Z]|\s+[58])?$", re.IGNORECASE)
DATE = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b")
ADDRESS = re.compile(
    r"^(?:\d{1,6}\s+[A-Z0-9 .'-]+(?:ST|STREET|AVE|AVENUE|RD|ROAD|BLVD|DR|DRIVE|PKWY)\b"
    r"|\d{1,6}\s+(?:[NSEW]|NORTH|SOUTH|EAST|WEST)\s+\d{1,6}"
    r"\s+(?:[NSEW]|NORTH|SOUTH|EAST|WEST)$)",
    re.IGNORECASE,
)
CITY_STATE = re.compile(
    r"^([A-Z0 .'-]+),?\s+([A-Z]{2})\s+(\d{5})(?:-\d{4})?$", re.IGNORECASE
)
EXCLUDE = re.compile(
    r"\b(?:SUBTOTAL|TOTAL|TAX|BALANCE|CHANGE|CASH|CREDIT|DEBIT|VISA|"
    r"MASTERCARD|DISCOVER|AMEX|PAYMENT|TENDER|SAVINGS|DISCOUNT|COUPON|"
    r"REWARDS|POINTS|PHONE|CARD|AUTH|APPROVED|ITEMS|QTY|YOU\s+SAVED)\b",
    re.IGNORECASE,
)
ITEM_CODE = re.compile(r"(?<!\d)\d{11,14}F?\b")
SPLIT_PRICE = re.compile(r"(\d{0,5}[.,]\d{2})\s+TF?", re.IGNORECASE)
SPLIT_CODE = re.compile(r"(\d{4}|\d{10,14})(?:\s+(.+))?")
WEIGHT_UNIT = r"(?:[l1]bs?|pounds?|kg|kilograms?|g|grams?|oz|ounces?)"
SPLIT_WEIGHT = re.compile(
    rf"(?<!\w)(?P<quantity>\d{{1,6}}(?:[.,]\d{{1,4}})?)\s*(?P<unit>{WEIGHT_UNIT})"
    rf"\s*(?:@|\bAT\b|0)\s*\$?(?P<rate>\d{{0,5}}[.,]\d{{2}})"
    rf"\s*(?:/\s*|PER\s+)(?P<rate_unit>{WEIGHT_UNIT})\s*$",
    re.IGNORECASE,
)
WALMART_WEIGHT = re.compile(
    rf"(?<!\w)(?P<quantity>\d{{1,6}}[.,]\d{{1,4}})\s*(?P<unit>{WEIGHT_UNIT})\.?"
    rf"\s*@\s*(?P<rate_quantity>\d{{1,6}}[.,]\d{{1,4}})\s*"
    rf"(?P<rate_unit>{WEIGHT_UNIT})\.?\s*/\s*\$?(?P<rate>\d{{0,5}}[.,]\d{{2}})$",
    re.IGNORECASE,
)
BARE_POUND_WEIGHT = re.compile(
    r"(?P<quantity>\d+[.,]\d+)\s+(?P<unit>[l1]bs?)", re.IGNORECASE
)
WEIGHT_UNITS = {
    "1b": "lb",
    "lb": "lb",
    "lbs": "lb",
    "1bs": "lb",
    "pound": "lb",
    "pounds": "lb",
    "oz": "oz",
    "ounce": "oz",
    "ounces": "oz",
    "kg": "kg",
    "kilogram": "kg",
    "kilograms": "kg",
    "g": "g",
    "gram": "g",
    "grams": "g",
}
SPLIT_SUMMARY = re.compile(
    r"^SUBTOTAL(?: +\d+)?[ \n]+(\d{0,5}[.,]\d{2})\n"
    r"TAX[ \n]+(\d{0,5}[.,]\d{2})\n"
    r"TOTAL[ \n]+(\d{0,5}[.,]\d{2})$",
    re.IGNORECASE | re.MULTILINE,
)


# Bump when parser output changes so stored initial results remain identifiable.
PARSER_VERSION = "6"


def cents(value: str) -> int:
    """Convert a printed decimal amount to integer cents.

    Parameters
    ----------
    value : str
        Amount with a period or comma decimal separator.

    Returns
    -------
    int
        Amount in cents.
    """
    whole, fraction = re.split(r"[.,]", value)
    return int(whole or "0") * 100 + int(fraction)


def matched_weight(detail: re.Match[str], price_cents: int) -> tuple[str, str]:
    """Return a normalized unit and a weight supported by the line price.

    Parameters
    ----------
    detail : re.Match[str]
        Explicit quantity, unit, and rate printed on the receipt.
    price_cents : int
        Printed extended price for the item.

    Returns
    -------
    tuple[str, str]
        Quantity text, or an empty value requiring review, and its unit.
    """
    quantity = detail["quantity"].replace(",", ".")
    unit = WEIGHT_UNITS[detail["unit"].lower()]
    groups = detail.groupdict()
    if Decimal(quantity) <= 0:
        return "", unit
    if "rate" in groups:
        rate_unit = WEIGHT_UNITS[detail["rate_unit"].lower()]
        rate_cents = cents(detail["rate"])
        basis = Decimal(groups.get("rate_quantity", "1").replace(",", "."))
        if unit != rate_unit or basis <= 0:
            return "", unit
        expected = (Decimal(quantity) * rate_cents / basis).quantize(
            Decimal(1), ROUND_HALF_UP
        )
        if abs(expected - price_cents) > 1:
            return "", unit
    return quantity, unit
