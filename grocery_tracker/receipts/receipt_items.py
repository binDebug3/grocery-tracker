"""Identify and interpret receipt purchase rows."""

from __future__ import annotations

import re
from dataclasses import dataclass

from grocery_tracker.receipts.receipt_patterns import (
    AMOUNT,
    BARE_POUND_WEIGHT,
    DATE,
    EXCLUDE,
    ITEM_CODE,
    QUANTITY_DETAIL,
    SMITHS_AMOUNT,
    SMITHS_DISCOUNT_AMOUNT,
    SMITHS_MARKERS,
    SMITHS_UHC_LABEL,
    SPLIT_WEIGHT,
    WALMART_WEIGHT,
    cents,
    matched_weight,
)
from grocery_tracker.receipts.receipt_price_recovery import (
    unpriced_coded_items,
)
from grocery_tracker.receipts.receipt_rows import (
    ReceiptRow,
)
from grocery_tracker.receipts.receipt_store_rules import (
    recover_smiths_items,
)
from grocery_tracker.receipts.receipt_types import ParsedItem


@dataclass
class PendingItem:
    """Remember the last unpriced item label and any following weight row."""

    name: str = ""
    code: str = ""
    confidence: float | None = None
    row: int = -1
    weight: re.Match[str] | None = None


def read_items(
    rows: list[ReceiptRow], texts: list[str], smiths: bool, payment_total: int | None
) -> list[ParsedItem]:
    """Read and order priced and unpriced purchases.

    Parameters
    ----------
    rows : list[ReceiptRow]
        OCR text grouped by horizontal position.
    texts : list[str]
        Individual nonempty OCR lines.
    smiths : bool
        Whether Smith's receipt rules apply.
    payment_total : int or None
        Printed payment amount, used to bound the purchase section.

    Returns
    -------
    list[ParsedItem]
        Suggestions in receipt order with source evidence.
    """
    item_amount = SMITHS_AMOUNT if smiths else AMOUNT
    first_purchase = _first_purchase_row(rows, item_amount, smiths)
    item_end = len(rows)
    if payment_total is not None:
        item_end = next(
            (
                index
                for index in range(first_purchase, len(rows))
                if re.match(r"TAX(?:[: ]|$)", rows[index][0], re.IGNORECASE)
            ),
            item_end,
        )
    items = _scan_purchase_rows(rows, item_amount, smiths, first_purchase, item_end)
    if smiths:
        recover_smiths_items(rows[:item_end], first_purchase, items)
    missing = unpriced_coded_items(
        [text for text, _ in rows] if smiths else texts, items
    )
    for item in [*missing, *items]:
        if smiths:
            item["ocr_order"] = item["source_rows"][0]
            continue
        name = str(item["raw_name"]).casefold()
        item["ocr_order"] = next(
            (index for index, text in enumerate(texts) if name in text.casefold()),
            len(texts),
        )
    return sorted([*missing, *items], key=lambda item: item["ocr_order"])


def _first_purchase_row(
    rows: list[ReceiptRow], item_amount: re.Pattern[str], smiths: bool
) -> int:
    """Find the first possible purchase and its preceding label or marker.

    Parameters
    ----------
    rows : list[ReceiptRow]
        OCR text grouped by horizontal position.
    item_amount : re.Pattern[str]
        Merchant-specific price pattern.
    smiths : bool
        Whether Smith's receipt markers apply.

    Returns
    -------
    int
        Starting row index, including any required preceding rows.
    """
    first_purchase = 0
    for index, (text, _) in enumerate(rows):
        amount = item_amount.search(text)
        if amount and not EXCLUDE.search(text):
            detail = text[: amount.start()]
            needs_previous = (
                not detail
                or QUANTITY_DETAIL.fullmatch(detail)
                or SPLIT_WEIGHT.fullmatch(detail.strip())
                or WALMART_WEIGHT.fullmatch(detail.strip())
                or BARE_POUND_WEIGHT.fullmatch(detail.strip())
            )
            first_purchase = max(0, index - 1) if needs_previous else index
            if first_purchase and (
                SPLIT_WEIGHT.fullmatch(rows[first_purchase][0])
                or WALMART_WEIGHT.fullmatch(rows[first_purchase][0])
            ):
                first_purchase -= 1
            if smiths and first_purchase and rows[first_purchase][0].upper() == "FV":
                first_purchase -= 1
            break
    return first_purchase


def _scan_purchase_rows(
    rows: list[ReceiptRow],
    item_amount: re.Pattern[str],
    smiths: bool,
    first_purchase: int,
    item_end: int,
) -> list[ParsedItem]:
    """Interpret rows until the purchase section ends.

    Parameters
    ----------
    rows : list[ReceiptRow]
        OCR text grouped by horizontal position.
    item_amount : re.Pattern[str]
        Merchant-specific price pattern.
    smiths : bool
        Whether Smith's receipt rules apply.
    first_purchase : int
        First candidate purchase row.
    item_end : int
        Exclusive search bound.

    Returns
    -------
    list[ParsedItem]
        Priced items in scan order.
    """
    items: list[ParsedItem] = []
    pending = PendingItem()
    discount_amount_row = -1
    for row_index in range(first_purchase, item_end):
        text, row_confidence = rows[row_index]
        if row_index == discount_amount_row:
            continue
        if re.match(
            r"(?:SUBTOTAL|(?:GRAND\s+)?TOTAL|TENDER|PAYMENT|\*{2,}\s*BALANCE)\b",
            text,
            re.IGNORECASE,
        ):
            break
        uhc_label = SMITHS_UHC_LABEL.match(text) if smiths else None
        if uhc_label:
            discount_amount_row = _apply_smiths_discount(
                rows, row_index, uhc_label, items[-1] if items else None
            )
            continue
        detail_weight = SPLIT_WEIGHT.fullmatch(text) or WALMART_WEIGHT.fullmatch(text)
        if detail_weight:
            _attach_weight(items, pending, row_index, text, detail_weight)
            continue
        amount = item_amount.search(text)
        if not amount:
            pending = (
                _read_pending_item(text, row_confidence, row_index, smiths) or pending
            )
            continue
        item = _read_priced_item(rows, row_index, item_amount, amount, pending, smiths)
        if item is not None:
            items.append(item)
            pending = PendingItem()
    return items


def _apply_smiths_discount(
    rows: list[ReceiptRow],
    row_index: int,
    label: re.Match[str],
    previous: ParsedItem | None,
) -> int:
    """Apply a verified one-cent Smith's adjustment to the preceding item.

    Parameters
    ----------
    rows : list[ReceiptRow]
        Grouped OCR text.
    row_index : int
        Row containing the discount label.
    label : re.Match[str]
        Matched Smith's discount label.
    previous : ParsedItem or None
        Last priced item.

    Returns
    -------
    int
        Consumed amount row, or -1 when the discount was skipped.
    """
    amount_text = rows[row_index][0][label.end() :]
    amount_row = row_index
    if not amount_text.strip() and row_index + 1 < len(rows):
        amount_row += 1
        amount_text = rows[amount_row][0]
    discount = SMITHS_DISCOUNT_AMOUNT.fullmatch(amount_text)
    if not discount or cents(discount[1]) != 1 or previous is None:
        return -1
    price = previous["price_cents"]
    if price is None or price <= 0:
        return -1
    previous["price_cents"] = price - 1
    for index in range(row_index, amount_row + 1):
        previous["source_rows"].append(index)
        previous["source_text"].append(rows[index][0])
    return amount_row


def _attach_weight(
    items: list[ParsedItem],
    pending: PendingItem,
    row_index: int,
    text: str,
    weight: re.Match[str],
) -> None:
    """Apply a separate weight row to its adjacent item or pending label.

    Parameters
    ----------
    items : list[ParsedItem]
        Items already priced in scan order.
    pending : PendingItem
        Candidate label for a later price.
    row_index : int
        Current weight row.
    text : str
        Original weight row text.
    weight : re.Match[str]
        Matched weight information.
    """
    if items:
        previous = items[-1]
        price = previous["price_cents"]
        if (
            price is not None
            and previous["unit"] == "each"
            and previous["quantity"] == "1"
            and previous["source_rows"][-1] == row_index - 1
        ):
            previous["quantity"], previous["unit"] = matched_weight(weight, price)
            previous["source_rows"].append(row_index)
            previous["source_text"].append(text)
            return
    if pending.row == row_index - 1:
        pending.weight = weight


def _read_pending_item(
    text: str, confidence: float | None, row_index: int, smiths: bool
) -> PendingItem | None:
    """Recognize a named item label before its price appears.

    Parameters
    ----------
    text : str
        Current OCR row.
    confidence : float or None
        Score of the OCR row.
    row_index : int
        Label row index.
    smiths : bool
        Whether isolated Smith's markers are ignored.

    Returns
    -------
    PendingItem or None
        New label evidence, if the row carries a product name.
    """
    if smiths and text.upper() in SMITHS_MARKERS:
        return None
    candidate, code = _name_and_code(text)
    if not re.search(r"[A-Z]", candidate, re.IGNORECASE) or EXCLUDE.search(candidate):
        return None
    return PendingItem(candidate, code, confidence, row_index)


def _name_and_code(text: str) -> tuple[str, str]:
    """Separate an item label from the printed product code and OCR flags.

    Parameters
    ----------
    text : str
        Printed item detail before the price.

    Returns
    -------
    tuple[str, str]
        Clean label and product code.
    """
    match = ITEM_CODE.search(text)
    candidate = ITEM_CODE.sub("", text).strip()
    candidate = re.sub(r"(?:^|\s+)F{1,3}$", "", candidate).strip()
    return candidate, match.group().rstrip("F") if match else ""


def _inline_weight(name: str, adjacent: bool) -> re.Match[str] | None:
    """Read any inline weight printed with a named or adjacent item.

    Parameters
    ----------
    name : str
        Printed item detail.
    adjacent : bool
        Whether a label was recognized on the preceding row.

    Returns
    -------
    re.Match or None
        Recognized weight detail.
    """
    weight = SPLIT_WEIGHT.search(name) or WALMART_WEIGHT.search(name)
    if not weight and adjacent:
        return BARE_POUND_WEIGHT.fullmatch(name)
    return weight


def _read_priced_item(
    rows: list[ReceiptRow],
    row_index: int,
    item_amount: re.Pattern[str],
    amount: re.Match[str],
    pending: PendingItem,
    smiths: bool,
) -> ParsedItem | None:
    """Match a priced row to its name, quantity, and source rows.

    Parameters
    ----------
    rows : list[ReceiptRow]
        Grouped OCR text.
    row_index : int
        Current price row.
    item_amount : re.Pattern[str]
        Merchant-specific price pattern.
    amount : re.Match[str]
        Price matched in the current row.
    pending : PendingItem
        Most recent unpriced item evidence.
    smiths : bool
        Whether Smith's marker rules apply.

    Returns
    -------
    ParsedItem or None
        A recognized priced item, if it has adequate name evidence.
    """
    text, row_confidence = rows[row_index]
    if EXCLUDE.search(text) or DATE.search(text):
        return None
    name, item_code = _name_and_code(text[: amount.start()].strip(" .:-$"))
    adjacent = pending.row == row_index - 1
    inline = _inline_weight(name, adjacent)
    if inline:
        name = name[: inline.start()].strip()
    weight = inline or (pending.weight if pending.row == row_index - 2 else None)
    count = QUANTITY_DETAIL.fullmatch(name)
    smiths_price = smiths and (
        adjacent
        or (pending.row == row_index - 2 and rows[row_index - 1][0].upper() == "FV")
    )
    standalone = item_amount.fullmatch(text) is not None
    coded_label = pending.code and adjacent
    if count and not coded_label:
        return None
    if standalone and not (smiths_price or coded_label or (weight and pending.name)):
        return None
    uses_pending = bool(
        pending.name and (count or standalone or (weight and not name and adjacent))
    )
    label = pending if uses_pending else PendingItem(name, item_code, row=row_index)
    if not label.name or not re.search(r"[A-Z]", label.name, re.IGNORECASE):
        return None
    price = cents(amount.group(1))
    quantity = count.group(1) if uses_pending and count else "1"
    unit = "each"
    if weight and (inline or uses_pending):
        quantity, unit = matched_weight(weight, price)
    sources = list(range(label.row, row_index + 1))
    scores = [
        score for score in (label.confidence, row_confidence) if score is not None
    ]
    return {
        "raw_name": label.name[:200],
        "item_code": label.code,
        "name": label.name[:200],
        "category": "Uncategorized",
        "quantity": quantity,
        "unit": unit,
        "price_cents": price,
        "ocr_confidence": min(scores, default=None),
        "source_rows": sources,
        "source_text": [rows[index][0] for index in sources],
    }
