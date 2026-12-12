"""Describe the receipt evidence and suggestions shared by processing stages."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, NotRequired, TypedDict

type ReceiptEvidence = Sequence[Mapping[str, object]]
type SummaryField = Literal["subtotal_cents", "tax_cents", "total_cents"]


class OCRLine(TypedDict):
    """Retain the recognized text, confidence, and source coordinates."""

    text: str
    confidence: float
    box: list[list[float]]


class ParsedItem(TypedDict):
    """Represent an editable purchase suggestion and its OCR provenance."""

    raw_name: str
    item_code: str
    name: str
    category: str
    quantity: str
    unit: str
    price_cents: int | None
    ocr_confidence: float | None
    source_rows: list[int]
    source_text: list[str]
    ocr_order: NotRequired[int]
    needs_price: NotRequired[bool]
    name_source: NotRequired[str]
    name_match_score: NotRequired[float]
    catalog_candidate: NotRequired[Mapping[str, object]]


class ReceiptTotals(TypedDict, total=False):
    """Represent amounts recovered from printed summary rows."""

    subtotal_cents: int | None
    tax_cents: int | None
    total_cents: int | None


class CostcoPurchase(ReceiptTotals):
    """Carry Costco items and any totals found in the store-specific layout."""

    items: list[ParsedItem]


class ParsedReceipt(TypedDict):
    """Represent the complete set of deterministic receipt suggestions."""

    parser_version: str
    merchant: str
    purchased_at: str
    street: str
    city: str
    state: str
    zip_code: str
    subtotal_cents: int | None
    tax_cents: int | None
    total_cents: int | None
    items: list[ParsedItem]
