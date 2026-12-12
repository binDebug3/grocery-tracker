"""Read receipt headers and reconcile printed totals."""

from __future__ import annotations

import re
from datetime import datetime
from itertools import pairwise

from grocery_tracker.receipts.receipt_patterns import (
    ADDRESS,
    AMOUNT,
    CITY_STATE,
    COSTCO_HEADER,
    DATE,
    SMITHS_HEADER,
    SPLIT_SUMMARY,
    TOTAL_LABEL,
    cents,
)
from grocery_tracker.receipts.receipt_price_recovery import (
    match_preceding_prices,
    split_priced_items,
)
from grocery_tracker.receipts.receipt_rows import (
    ReceiptRow,
)
from grocery_tracker.receipts.receipt_types import (
    ParsedReceipt,
    ReceiptEvidence,
    ReceiptTotals,
)


def read_header(texts: list[str], result: ParsedReceipt) -> tuple[bool, bool]:
    """Read merchant, date, and location.

    Parameters
    ----------
    texts : list[str]
        Nonempty OCR lines in reading order.
    result : ParsedReceipt
        Receipt suggestions updated in place.

    Returns
    -------
    tuple[bool, bool]
        Flags for Costco and Smith’s receipt layouts.
    """
    result["merchant"] = next(
        (
            text[:200]
            for text in texts[:8]
            if not re.search(r"SURVEY|FEEDBACK|THANK|ID\s*#|^\d", text, re.IGNORECASE)
        ),
        texts[0][:200],
    )
    reams_header = next(
        (
            text
            for text in texts[:8]
            if re.fullmatch(r"REAMS[’']? SPRINGVILLE", text, re.IGNORECASE)
        ),
        None,
    )
    if reams_header:
        result["merchant"] = reams_header
    costco = any(COSTCO_HEADER.fullmatch(text) for text in texts[:8])
    if costco:
        result.update({"merchant": "Costco", "parser_version": "heuristic-10"})
    smiths = SMITHS_HEADER.fullmatch(result["merchant"]) is not None
    if smiths:
        result.update({"merchant": "Smith's", "parser_version": "heuristic-12"})
    _read_date_and_location(texts, result)
    return costco, smiths


def _read_date_and_location(texts: list[str], result: ParsedReceipt) -> None:
    """Read a date and any complete or wrapped address fields.

    Parameters
    ----------
    texts : list[str]
        Nonempty OCR lines in reading order.
    result : ParsedReceipt
        Receipt to populate with header fields.
    """
    for text in texts:
        date = DATE.search(text)
        if date and not result["purchased_at"]:
            try:
                month, day, year = (int(part) for part in date.groups())
                year += 2000 if year < 100 else 0
                result["purchased_at"] = datetime(year, month, day).date().isoformat()
            except ValueError:
                pass
        address = re.sub(r"\bBIVD\.?$", "Blvd.", text, flags=re.IGNORECASE)
        if ADDRESS.search(address) and not result["street"]:
            result["street"] = address[:200]
        location = CITY_STATE.match(text)
        if location and not result["city"]:
            result["city"], result["state"], result["zip_code"] = location.groups()
            result["city"] = result["city"].replace("0", "O").strip()
    for text, following in pairwise(texts[:12]):
        joined = f"{text} {following}"
        if not result["street"] and ADDRESS.fullmatch(joined):
            result["street"] = joined[:200]
        if not result["city"] and re.match(
            r"[A-Z]{2}\s+\d{5}", following, re.IGNORECASE
        ):
            location = CITY_STATE.fullmatch(joined)
            if location:
                city, result["state"], result["zip_code"] = location.groups()
                result["city"] = city.replace("0", "O").strip()


def read_totals(
    lines: ReceiptEvidence,
    texts: list[str],
    rows: list[ReceiptRow],
    result: ParsedReceipt,
) -> None:
    """Read labeled and positionally aligned totals.

    Parameters
    ----------
    lines : ReceiptEvidence
        Original OCR evidence.
    texts : list[str]
        Nonempty OCR lines in reading order.
    rows : list[ReceiptRow]
        OCR text grouped by horizontal position.
    result : ParsedReceipt
        Receipt suggestions updated in place.
    """
    tax_amounts: list[int] = []
    for text, _ in rows:
        amount = AMOUNT.search(text)
        if not amount:
            continue
        if re.search(r"\bSUBTOTAL\b", text, re.IGNORECASE):
            result["subtotal_cents"] = cents(amount.group(1))
        elif re.search(r"\b(?:SALES\s+TAX|TAX)\b", text, re.IGNORECASE):
            tax_amounts.append(cents(amount.group(1)))
        if TOTAL_LABEL.fullmatch(text[: amount.start()]):
            result["total_cents"] = cents(amount.group(1))
    if not tax_amounts:
        for label, value in pairwise(texts):
            amount = AMOUNT.fullmatch(value)
            if amount and re.fullmatch(r"(?:SALES\s+)?TAX:?", label, re.IGNORECASE):
                tax_amounts.append(cents(amount.group(1)))
    if tax_amounts:
        result["tax_cents"] = sum(tax_amounts)
    apply_totals(result, positioned_summary(lines))


def apply_totals(result: ParsedReceipt, totals: ReceiptTotals) -> None:
    """Update only the amounts that could be read from the receipt.

    Parameters
    ----------
    result : ParsedReceipt
        Receipt suggestions receiving the recognized amounts.
    totals : ReceiptTotals
        Summary fields provided by a parser stage.
    """
    for field in ("subtotal_cents", "tax_cents", "total_cents"):
        if field in totals:
            result[field] = totals[field]


def printed_totals(texts: list[str]) -> set[int]:
    """Find prices printed alongside or immediately after explicit total labels.

    Parameters
    ----------
    texts : list[str]
        OCR fragments or grouped rows in reading order.

    Returns
    -------
    set[int]
        Candidate printed totals in cents.
    """
    totals = set()
    for index, text in enumerate(texts):
        amount = AMOUNT.search(text)
        if amount and TOTAL_LABEL.fullmatch(text[: amount.start()]):
            totals.add(cents(amount.group(1)))
        elif TOTAL_LABEL.fullmatch(text) and index + 1 < len(texts):
            following = AMOUNT.fullmatch(texts[index + 1])
            if following:
                totals.add(cents(following.group(1)))
    return totals


def positioned_summary(lines: ReceiptEvidence) -> ReceiptTotals:
    """Recover summary amounts from OCR boxes with staggered label rows.

    Parameters
    ----------
    lines : ReceiptEvidence
        OCR text boxes with optional positions.

    Returns
    -------
    ReceiptTotals
        Values supported by nearby boxes and, when possible, arithmetic.
    """
    labels: list[tuple[float, float, str]] = []
    amounts: list[tuple[float, float, int]] = []
    for line in lines:
        box = line.get("box")
        if not isinstance(box, list) or not box:
            continue
        try:
            x = min(float(point[0]) for point in box)
            y = sum(float(point[1]) for point in box) / len(box)
        except (IndexError, TypeError, ValueError):
            continue
        text = str(line.get("text", "")).strip()
        label = re.fullmatch(r"SUBTOTAL|TAX\d*|TOTAL(?:\s+DUE)?", text, re.IGNORECASE)
        if label:
            labels.append((y, x, label.group().upper()))
            continue
        amount = AMOUNT.fullmatch(text)
        if amount:
            amounts.append((y, x, cents(amount.group(1))))
    return _match_positioned_totals(labels, amounts)


def _match_positioned_totals(
    labels: list[tuple[float, float, str]],
    amounts: list[tuple[float, float, int]],
) -> ReceiptTotals:
    """Match amount boxes to nearby summary labels.

    Parameters
    ----------
    labels : list[tuple[float, float, str]]
        Vertical position, horizontal position, and printed label.
    amounts : list[tuple[float, float, int]]
        Vertical position, horizontal position, and amount in cents.

    Returns
    -------
    ReceiptTotals
        Recognized amounts supported by position and arithmetic.
    """
    totals = [label for label in labels if label[2].startswith("TOTAL")]
    if not totals:
        return {}
    total_label = max(totals)
    nearby = [
        amount
        for amount in amounts
        if amount[1] > total_label[1] + 80 and abs(amount[0] - total_label[0]) <= 30
    ]
    result: ReceiptTotals = {}
    if nearby:
        result["total_cents"] = min(
            nearby, key=lambda amount: abs(amount[0] - total_label[0])
        )[2]
    subtotals = [label for label in labels if label[2] == "SUBTOTAL"]
    if not subtotals or "total_cents" not in result:
        return result
    subtotal_label = max(
        (label for label in subtotals if label[0] < total_label[0]),
        default=None,
    )
    if subtotal_label is None:
        return result
    taxes = sorted(
        label
        for label in labels
        if label[2].startswith("TAX") and subtotal_label[0] < label[0] < total_label[0]
    )
    summary_amounts = sorted(
        amount
        for amount in amounts
        if subtotal_label[0] - 100 <= amount[0] <= total_label[0] + 55
        and amount[1]
        > max(label[1] for label in [subtotal_label, *taxes, total_label]) + 80
    )
    width = len(taxes) + 2
    for start in range(len(summary_amounts) - width + 1):
        values = [amount[2] for amount in summary_amounts[start : start + width]]
        if values[-1] == result["total_cents"] and sum(values[:-1]) == values[-1]:
            result["subtotal_cents"] = values[0]
            if taxes:
                result["tax_cents"] = sum(values[1:-1])
            break
    return result


def reconcile_totals(
    lines: ReceiptEvidence,
    texts: list[str],
    rows: list[ReceiptRow],
    source_indexes: list[int],
    payment_total: int | None,
    result: ParsedReceipt,
) -> None:
    """Reconcile printed totals against recognized purchases.

    Parameters
    ----------
    lines : ReceiptEvidence
        Original OCR evidence.
    texts : list[str]
        Nonempty OCR lines in reading order.
    rows : list[ReceiptRow]
        OCR text grouped by horizontal position.
    source_indexes : list[int]
        Original line indices for the nonempty text.
    payment_total : int or None
        Amount found on a payment reference row.
    result : ParsedReceipt
        Receipt suggestions updated in place.
    """
    summary_text = "\n".join(texts)
    split_summary = SPLIT_SUMMARY.search(summary_text)
    if split_summary is None:
        reversed_subtotal = re.sub(
            r"^(\d+[.,]\d{2})\nSUBTOTAL$",
            r"SUBTOTAL \1",
            summary_text,
            flags=re.MULTILINE | re.IGNORECASE,
        )
        split_summary = SPLIT_SUMMARY.search(reversed_subtotal)
    if split_summary:
        subtotal, tax, total = map(cents, split_summary.groups())
        if subtotal + tax == total:
            if [text for text, _ in rows] == texts and re.search(
                r"\bWALMART\b", " ".join(texts[:8]), re.IGNORECASE
            ):
                match_preceding_prices(result["items"], rows, subtotal, AMOUNT)
            baseline_total = sum(item["price_cents"] or 0 for item in result["items"])
            if baseline_total != subtotal:
                items = split_priced_items(lines, texts, source_indexes)
                if (
                    items
                    and sum(item["price_cents"] or 0 for item in items) == subtotal
                ):
                    result.update(
                        {
                            "items": items,
                            "subtotal_cents": subtotal,
                            "tax_cents": tax,
                            "total_cents": total,
                        }
                    )
    _choose_total(texts, rows, payment_total, result)


def _choose_total(
    texts: list[str],
    rows: list[ReceiptRow],
    payment_total: int | None,
    result: ParsedReceipt,
) -> None:
    """Select a viable printed total for the recognized item sum.

    Parameters
    ----------
    texts : list[str]
        Individual OCR lines.
    rows : list[ReceiptRow]
        Text grouped by horizontal position.
    payment_total : int or None
        Unique amount printed on a payment reference line.
    result : ParsedReceipt
        Receipt and item prices to reconcile.
    """
    item_sum = sum(item["price_cents"] or 0 for item in result["items"])
    if result["total_cents"] is None or result["total_cents"] < item_sum:
        candidates = printed_totals(texts) | printed_totals([text for text, _ in rows])
        viable = {value for value in candidates if value >= item_sum}
        known_tax = result["tax_cents"]
        if known_tax is not None and item_sum + known_tax in viable:
            result["total_cents"] = item_sum + known_tax
        elif len(viable) == 1:
            result["total_cents"] = viable.pop()
    if payment_total is not None and result["total_cents"] is None:
        result["total_cents"] = payment_total
