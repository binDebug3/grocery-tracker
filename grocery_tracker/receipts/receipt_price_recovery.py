"""Recover detached prices and identify unpriced item rows."""

from __future__ import annotations

import re

from grocery_tracker.receipts.receipt_patterns import (
    AMOUNT,
    EXCLUDE,
    ITEM_CODE,
    SPLIT_CODE,
    SPLIT_PRICE,
    SPLIT_WEIGHT,
    cents,
    matched_weight,
)
from grocery_tracker.receipts.receipt_types import ParsedItem, ReceiptEvidence


def match_preceding_prices(
    items: list[ParsedItem],
    rows: list[tuple[str, float | None]],
    subtotal: int,
    amount_pattern: re.Pattern[str],
) -> None:
    """Apply a complete, subtotal-validated assignment of preceding prices.

    Parameters
    ----------
    items : list[ParsedItem]
        Parsed items with their grouped OCR row references.
    rows : list[tuple[str, float | None]]
        Grouped text and confidence for each OCR row.
    subtotal : int
        Printed subtotal validated against tax and total when necessary.
    amount_pattern : re.Pattern[str]
        Merchant-specific pattern for standalone amounts.
    """
    if sum(item["price_cents"] or 0 for item in items) == subtotal:
        return
    replacements = []
    consumed: set[int] = set()
    assigned_total = 0
    for item in items:
        sources = item["source_rows"]
        if not item["item_code"]:
            return
        label = next(
            (index for index in sources if item["item_code"] in rows[index][0]),
            None,
        )
        if label is None:
            return
        inline = amount_pattern.search(rows[label][0])
        if inline or item["unit"] != "each" or item["quantity"] != "1":
            if item["price_cents"] is None or consumed.intersection(sources):
                return
            assigned_total += item["price_cents"]
            consumed.update(sources)
            continue
        price_index = _preceding_price_row(rows, label)
        if (
            price_index < 0
            or consumed.intersection((price_index, label))
            or (amount := amount_pattern.fullmatch(rows[price_index][0])) is None
        ):
            return
        price = cents(amount[1])
        replacements.append((item, price_index, label, price))
        assigned_total += price
        consumed.update((price_index, label))
    if assigned_total != subtotal:
        return
    for item, price_index, label, price in replacements:
        sources = [price_index, label]
        scores = [score for index in sources if (score := rows[index][1]) is not None]
        item["price_cents"] = price
        item["source_rows"] = sources
        item["source_text"] = [rows[index][0] for index in sources]
        item["ocr_confidence"] = min(scores, default=None)


def _preceding_price_row(rows: list[tuple[str, float | None]], label: int) -> int:
    """Find the preceding row after skipping isolated OCR flags.

    Parameters
    ----------
    rows : list[tuple[str, float | None]]
        Grouped OCR rows.
    label : int
        Row with the printed item code.

    Returns
    -------
    int
        Candidate price row, or -1 if there is no preceding row.
    """
    price_index = label - 1
    while price_index >= 0 and re.fullmatch(r"[A-Z]", rows[price_index][0]):
        price_index -= 1
    return price_index


def split_priced_items(
    lines: ReceiptEvidence, texts: list[str], source_indexes: list[int]
) -> list[ParsedItem]:
    """Pair standalone flagged prices with adjacent names and product codes.

    Parameters
    ----------
    lines : ReceiptEvidence
        Original OCR lines with optional confidence scores.
    texts : list[str]
        Nonempty OCR text fragments in reading order.
    source_indexes : list[int]
        Original OCR line index of each text fragment.

    Returns
    -------
    list[ParsedItem]
        Candidate items for validation against the printed subtotal.
    """
    items: list[ParsedItem] = []
    used_prices: set[int] = set()
    for index, text in enumerate(texts):
        if re.match(r"SUBTOTAL\b", text, re.IGNORECASE):
            break
        code = SPLIT_CODE.fullmatch(text)
        if code is None or index < 2:
            continue
        weight = SPLIT_WEIGHT.fullmatch(code[2] or "")
        if code[2] and not weight:
            continue
        price_index, name_index = index - 1, index - 2
        price = SPLIT_PRICE.fullmatch(texts[price_index])
        if price is None:
            price_index, name_index = name_index, price_index
            price = SPLIT_PRICE.fullmatch(texts[price_index])
        name = texts[name_index]
        if (
            price is None
            or price_index in used_prices
            or EXCLUDE.search(name)
            or not re.search(r"[A-Za-z]", name)
            or SPLIT_CODE.fullmatch(name)
            or AMOUNT.search(name)
            or SPLIT_PRICE.fullmatch(name)
        ):
            continue
        used_prices.add(price_index)
        source_text = texts[index - 2 : index + 1]
        sources = source_indexes[index - 2 : index + 1]
        if not weight and index + 1 < len(texts):
            weight = SPLIT_WEIGHT.fullmatch(texts[index + 1])
            if weight:
                sources.append(source_indexes[index + 1])
                source_text.append(texts[index + 1])
        scores = [
            score
            for source in sources
            if isinstance(score := lines[source].get("confidence"), (int, float))
            and not isinstance(score, bool)
            and 0 <= score <= 1
        ]
        price_cents = cents(price[1])
        quantity, unit = (
            matched_weight(weight, price_cents) if weight else ("1", "each")
        )
        items.append(
            {
                "raw_name": name[:200],
                "item_code": code[1],
                "name": name[:200],
                "category": "Uncategorized",
                "quantity": quantity,
                "unit": unit,
                "price_cents": price_cents,
                "ocr_confidence": round(min(scores), 4) if scores else None,
                "source_rows": sources,
                "source_text": source_text,
                "ocr_order": name_index,
            }
        )
    return items


def unpriced_coded_items(
    texts: list[str], parsed_items: list[ParsedItem]
) -> list[ParsedItem]:
    """Surface named coded items whose price could not be read safely.

    Parameters
    ----------
    texts : list[str]
        OCR lines in reading order.
    parsed_items : list[ParsedItem]
        Items already paired with prices.

    Returns
    -------
    list[ParsedItem]
        Additional review items with blank prices.
    """
    known_codes = {item["item_code"] for item in parsed_items if item["item_code"]}
    known_names = {item["raw_name"].casefold() for item in parsed_items}
    missing: list[ParsedItem] = []
    for index, text in enumerate(texts):
        if re.search(r"\b(?:SUBTOTAL|TOTAL)\b", text, re.IGNORECASE):
            break
        name = text
        source_text = [text]
        normalized = re.sub(r"\s+F$", "F", text)
        inline_code = ITEM_CODE.search(normalized)
        code_match: re.Match[str] | None
        if inline_code and inline_code.end() == len(normalized):
            name = text[: inline_code.start()].strip()
            code_match = inline_code
        elif index + 1 < len(texts):
            following = texts[index + 1]
            code_match = ITEM_CODE.fullmatch(re.sub(r"\s+F$", "F", following))
            source_text.append(following)
        else:
            continue
        if (
            code_match is None
            or AMOUNT.search(name)
            or EXCLUDE.search(name)
            or name.casefold() in known_names
            or name.casefold() in {"great value", "walmart"}
            or len(re.sub(r"[^A-Za-z]", "", name)) < 4
        ):
            continue
        code = code_match.group().rstrip("F")
        if code in known_codes:
            continue
        missing.append(
            {
                "raw_name": name[:200],
                "item_code": code,
                "name": name[:200],
                "category": "Uncategorized",
                "quantity": "1",
                "unit": "each",
                "price_cents": None,
                "ocr_confidence": None,
                "needs_price": True,
                "source_rows": list(range(index, index + len(source_text))),
                "source_text": source_text,
            }
        )
        known_codes.add(code)
    return missing
