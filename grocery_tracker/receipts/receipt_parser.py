"""Orchestrate receipt parsing from OCR lines."""

from __future__ import annotations

import re

from grocery_tracker.receipts.receipt_items import (
    read_items,
)
from grocery_tracker.receipts.receipt_patterns import (
    PARSER_VERSION,
    SMITHS_HEADER,
    WEIGHT_UNITS,
    cents,
    matched_weight,
)
from grocery_tracker.receipts.receipt_rows import (
    group_rows,
)
from grocery_tracker.receipts.receipt_store_rules import (
    parse_costco_rows,
    smiths_item_rows,
)
from grocery_tracker.receipts.receipt_summary import (
    apply_totals,
    read_header,
    read_totals,
    reconcile_totals,
)
from grocery_tracker.receipts.receipt_types import ParsedReceipt, ReceiptEvidence

__all__ = [
    "PARSER_VERSION",
    "SMITHS_HEADER",
    "WEIGHT_UNITS",
    "matched_weight",
    "parse_lines",
]


def parse_lines(lines: ReceiptEvidence) -> ParsedReceipt:
    """Suggest receipt fields from OCR without asserting purchase facts.

    Parameters
    ----------
    lines : ReceiptEvidence
        OCR lines in reading order.

    Returns
    -------
    ParsedReceipt
        Editable header and item suggestions with parser provenance.
    """
    texts = [str(line.get("text", "")).strip() for line in lines]
    source_indexes = [index for index, text in enumerate(texts) if text]
    texts = [texts[index] for index in source_indexes]
    rows = group_rows(lines)
    result: ParsedReceipt = {
        "parser_version": "heuristic-9",
        "merchant": "",
        "purchased_at": "",
        "street": "",
        "city": "",
        "state": "",
        "zip_code": "",
        "subtotal_cents": None,
        "tax_cents": None,
        "total_cents": None,
        "items": [],
    }
    if not texts:
        return result
    costco, smiths = read_header(texts, result)
    if costco:
        costco_result = parse_costco_rows(rows)
        result["items"] = costco_result["items"]
        apply_totals(result, costco_result)
        return result
    if smiths:
        rows = smiths_item_rows(rows)
    read_totals(lines, texts, rows, result)
    payment_total = None
    if smiths:
        payment_totals = {
            cents(match[1])
            for text in texts
            if (
                match := re.fullmatch(
                    r"REF\s*#\s*:\s*\S+\s+TOTAL:\s*(\d+[.,]\d{2})",
                    text,
                    re.IGNORECASE,
                )
            )
        }
        if len(payment_totals) == 1:
            payment_total = payment_totals.pop()
    result["items"] = read_items(rows, texts, smiths, payment_total)
    reconcile_totals(lines, texts, rows, source_indexes, payment_total, result)
    return result
