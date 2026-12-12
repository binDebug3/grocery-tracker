"""Handle merchant-specific OCR layouts and corrections."""

from __future__ import annotations

import re

from grocery_tracker.receipts.receipt_patterns import (
    ADDRESS,
    COSTCO_AMOUNT,
    COSTCO_ITEM,
    COSTCO_LEADING_MARKER,
    EXCLUDE,
    SMITHS_AMOUNT,
    SMITHS_MARKERS,
    cents,
)
from grocery_tracker.receipts.receipt_price_recovery import (
    match_preceding_prices,
)
from grocery_tracker.receipts.receipt_rows import ReceiptRow
from grocery_tracker.receipts.receipt_types import (
    CostcoPurchase,
    ParsedItem,
    ReceiptTotals,
    SummaryField,
)


def smiths_item_rows(
    rows: list[tuple[str, float | None]],
) -> list[tuple[str, float | None]]:
    """Join isolated Smith's item markers to their neighboring labels.

    Parameters
    ----------
    rows : list of tuple
        OCR rows and confidence scores in receipt order.

    Returns
    -------
    list of tuple
        Rows with split printed labels reconstructed.
    """
    joined: list[tuple[str, float | None]] = []
    prefix: tuple[str, float | None] | None = None
    for text, score in rows:
        if text.upper() in {"WT", "UT"}:
            prefix = (text, score)
            continue
        if prefix:
            if re.match(r"[A-Z]", text, re.IGNORECASE) and not EXCLUDE.search(text):
                text = f"{prefix[0]} {text}"
                scores = [value for value in (prefix[1], score) if value is not None]
                score = min(scores, default=None)
            else:
                joined.append(prefix)
            prefix = None
        if text.upper() in {"FV", "FY"} and joined:
            label, label_score = joined[-1]
            if re.match(r"[A-Z]", label, re.IGNORECASE) and not SMITHS_AMOUNT.search(
                label
            ):
                scores = [value for value in (label_score, score) if value is not None]
                joined[-1] = (f"{label} {text}", min(scores, default=None))
                continue
        joined.append((text, score))
    if prefix:
        joined.append(prefix)
    return joined


def recover_smiths_items(
    rows: list[tuple[str, float | None]],
    first_purchase: int,
    items: list[ParsedItem],
) -> None:
    """Keep Smith's labels backed by a damaged or displaced amount.

    Parameters
    ----------
    rows : list of tuple
        Grouped OCR rows and confidence scores.
    first_purchase : int
        First row with evidence of a purchase.
    items : list of dict
        Parsed items, extended with the recovered rows.
    """
    used = {index for item in items for index in item["source_rows"]}
    damaged_amount = re.compile(r"\d{1,5}(?:[.,]\d?)?(?:\s+[A-Z58])?$")
    inline_damage = re.compile(
        r"(?P<label>.+?)\s+(?:\d{3,5}|\d+[.,]\d?)(?:\s+[A-Z58])?$",
        re.IGNORECASE,
    )
    for index in range(first_purchase, len(rows) - 1):
        text, confidence = rows[index]
        if EXCLUDE.search(text) and re.match(
            r"(?:\*+\s*)?(?:TAX|SUBTOTAL|TOTAL|BALANCE)\b", text, re.IGNORECASE
        ):
            break
        damaged = inline_damage.fullmatch(text)
        label = damaged["label"] if damaged else text
        if (
            index in used
            or EXCLUDE.search(text)
            or text.upper() in SMITHS_MARKERS
            or not re.fullmatch(r"[A-Z][A-Z0-9 &.'’/-]{2,}", label, re.IGNORECASE)
            or SMITHS_AMOUNT.search(text)
            or text.upper().startswith(("UHC ", "FRESH VALUE "))
        ):
            continue
        following = rows[index + 1][0]
        preceding = rows[index - 1][0] if index else ""
        amount = SMITHS_AMOUNT.fullmatch(preceding)
        price = None
        if damaged:
            sources = [index]
        elif index + 1 not in used and damaged_amount.fullmatch(following):
            sources = [index, index + 1]
        elif amount and index - 1 not in used and index - 2 in used:
            sources = [index - 1, index]
            price = cents(amount.group(1))
        else:
            continue
        used.update(sources)
        items.append(
            {
                "raw_name": label[:200],
                "item_code": "",
                "name": label[:200],
                "category": "Uncategorized",
                "quantity": "1",
                "unit": "each",
                "price_cents": price,
                "ocr_confidence": confidence,
                "needs_price": price is None,
                "source_rows": sources,
                "source_text": [rows[source][0] for source in sources],
            }
        )


def parse_costco_rows(
    rows: list[tuple[str, float | None]],
) -> CostcoPurchase:
    """Extract Costco line items and the printed purchase summary.

    Parameters
    ----------
    rows : list[tuple[str, float | None]]
        Grouped OCR rows with optional confidence scores.

    Returns
    -------
    CostcoPurchase
        Editable items with source evidence and any printed summary amounts.
    """
    fields: dict[str, SummaryField] = {
        "SUBTOTAL": "subtotal_cents",
        "TAX": "tax_cents",
        "TRX": "tax_cents",
        "TX": "tax_cents",
        "TOTAL": "total_cents",
        "TOTAL TAX": "tax_cents",
    }
    items: list[ParsedItem] = []
    summary: ReceiptTotals = {}
    prices_started = False
    summary_started = False
    # On tilted photos, detached prices can sort above their labels.
    prices_first = any(
        text.lstrip("* ").upper() == "TOTAL"
        and index > 0
        and COSTCO_AMOUNT.fullmatch(rows[index - 1][0])
        and (index + 1 == len(rows) or not COSTCO_AMOUNT.fullmatch(rows[index + 1][0]))
        for index, (text, _) in enumerate(rows)
    )
    price_offset = -1 if prices_first else 1
    for index, (text, _) in enumerate(rows):
        amount = COSTCO_AMOUNT.search(text)
        label = (text[: amount.start()] if amount else text).strip(" :")
        summary_label = " ".join(label.lstrip("* ").upper().split())
        field = fields.get(summary_label)
        if field:
            summary_started = True
            price_index = index + price_offset
            if not amount and 0 <= price_index < len(rows):
                amount = COSTCO_AMOUNT.fullmatch(rows[price_index][0])
            if amount:
                summary.setdefault(field, cents(amount.group(1)))
            continue
        if summary_started:
            continue
        item = COSTCO_ITEM.fullmatch(label)
        if not item or not re.search(r"[A-Z]", item["name"], re.IGNORECASE):
            continue
        # Grid-style street addresses can start with a four-digit number.
        if not prices_started and not amount and ADDRESS.fullmatch(text):
            continue
        previous_source = items[-1]["source_rows"][-1] if items else -1
        amount, sources = _costco_item_price(
            rows, index, previous_source, prices_first, amount
        )
        scores = [rows[source][1] for source in sources]
        known_scores = [score for score in scores if score is not None]
        name = item["name"][:200]
        prices_started = prices_started or amount is not None
        items.append(
            {
                "raw_name": name,
                "item_code": item["code"],
                "name": name,
                "category": "Uncategorized",
                "quantity": "1",
                "unit": "each",
                "price_cents": cents(amount.group(1)) if amount else None,
                "ocr_confidence": min(known_scores, default=None),
                "ocr_order": index,
                "source_rows": sources,
                "source_text": [rows[source][0] for source in sources],
            }
        )
    if summary.get("subtotal_cents") is None and summary_started:
        _recover_costco_subtotal(rows, summary)
    subtotal = summary.get("subtotal_cents")
    if subtotal is not None:
        match_preceding_prices(items, rows, subtotal, COSTCO_AMOUNT)
    return {"items": items, **summary}


def _costco_item_price(
    rows: list[ReceiptRow],
    index: int,
    previous_source: int,
    prices_first: bool,
    amount: re.Match[str] | None,
) -> tuple[re.Match[str] | None, list[int]]:
    """Find a printed Costco price beside, above, or below its item code.

    Parameters
    ----------
    rows : list[ReceiptRow]
        Grouped OCR text.
    index : int
        Row containing the item code.
    previous_source : int
        Last OCR row already used by the preceding item.
    prices_first : bool
        Whether prices sort before labels in the summary.
    amount : re.Match or None
        Price already found on the item code row.

    Returns
    -------
    tuple
        Matched price and its source rows.
    """
    sources = [index]
    # A skewed line can put the marked price above its item code.
    if not amount and index - 1 > previous_source:
        preceding, _ = rows[index - 1]
        marker = COSTCO_LEADING_MARKER.match(preceding)
        if marker or prices_first:
            offset = marker.end() if marker else 0
            amount = COSTCO_AMOUNT.fullmatch(preceding[offset:])
            if amount:
                sources.insert(0, index - 1)
    if not amount and not prices_first and index + 1 < len(rows):
        amount = COSTCO_AMOUNT.fullmatch(rows[index + 1][0])
        if amount:
            sources.append(index + 1)
    return amount, sources


def _recover_costco_subtotal(rows: list[ReceiptRow], summary: ReceiptTotals) -> None:
    """Recover a detached subtotal when the total and tax confirm it.

    Parameters
    ----------
    rows : list[ReceiptRow]
        Grouped OCR text.
    summary : ReceiptTotals
        Amounts already found in the Costco summary.
    """
    for index, (text, _) in enumerate(rows):
        if index and text.upper() == "SUBTOTAL":
            preceding_amount = COSTCO_AMOUNT.fullmatch(rows[index - 1][0])
            tax = summary.get("tax_cents")
            total = summary.get("total_cents")
            if (
                preceding_amount
                and tax is not None
                and total == cents(preceding_amount[1]) + tax
            ):
                summary["subtotal_cents"] = cents(preceding_amount[1])
            break
