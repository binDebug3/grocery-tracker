"""Create conservative review suggestions from saved receipt OCR lines."""

from __future__ import annotations

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from typing import Any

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
        rate_cents = _cents(detail["rate"])
        basis = Decimal(groups.get("rate_quantity", "1").replace(",", "."))
        if unit != rate_unit or basis <= 0:
            return "", unit
        expected = (Decimal(quantity) * rate_cents / basis).quantize(
            Decimal(1), ROUND_HALF_UP
        )
        if abs(expected - price_cents) > 1:
            return "", unit
    return quantity, unit


def parse_lines(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """Suggest receipt fields from OCR without asserting purchase facts.

    Parameters
    ----------
    lines : list[dict[str, Any]]
        OCR lines in reading order.

    Returns
    -------
    dict[str, Any]
        Editable header and item suggestions with parser provenance.
    """
    texts = [str(line.get("text", "")).strip() for line in lines]
    source_indexes = [index for index, text in enumerate(texts) if text]
    texts = [texts[index] for index in source_indexes]
    rows = _group_rows(lines)
    result: dict[str, Any] = {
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
        result.update(merchant="Costco", parser_version="heuristic-10")
    smiths = SMITHS_HEADER.fullmatch(result["merchant"]) is not None
    if smiths:
        result.update(merchant="Smith's", parser_version="heuristic-12")
        rows = _smiths_item_rows(rows)
    item_amount = SMITHS_AMOUNT if smiths else AMOUNT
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
    if costco:
        result.update(_parse_costco_rows(rows))
        return result
    tax_amounts: list[int] = []
    for text, _ in rows:
        amount = AMOUNT.search(text)
        if not amount:
            continue
        if re.search(r"\bSUBTOTAL\b", text, re.IGNORECASE):
            result["subtotal_cents"] = _cents(amount.group(1))
        elif re.search(r"\b(?:SALES\s+TAX|TAX)\b", text, re.IGNORECASE):
            tax_amounts.append(_cents(amount.group(1)))
        if TOTAL_LABEL.fullmatch(text[: amount.start()]):
            result["total_cents"] = _cents(amount.group(1))
    if not tax_amounts:
        for label, value in pairwise(texts):
            amount = AMOUNT.fullmatch(value)
            if amount and re.fullmatch(r"(?:SALES\s+)?TAX:?", label, re.IGNORECASE):
                tax_amounts.append(_cents(amount.group(1)))
    if tax_amounts:
        result["tax_cents"] = sum(tax_amounts)
    result.update(_positioned_summary(lines))
    payment_total = None
    if smiths:
        payment_totals = {
            _cents(match[1])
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
    pending_name = ""
    pending_code = ""
    pending_confidence: float | None = None
    pending_row = -1
    pending_weight: re.Match[str] | None = None
    discount_amount_row = -1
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
            amount_text = text[uhc_label.end() :]
            amount_row = row_index
            if not amount_text.strip() and row_index + 1 < len(rows):
                amount_row += 1
                amount_text = rows[amount_row][0]
            discount = SMITHS_DISCOUNT_AMOUNT.fullmatch(amount_text)
            if discount and _cents(discount[1]) == 1 and result["items"]:
                previous = result["items"][-1]
                if previous["price_cents"] > 0:
                    previous["price_cents"] -= 1
                    discount_amount_row = amount_row
                    for index in range(row_index, amount_row + 1):
                        previous["source_rows"].append(index)
                        previous["source_text"].append(rows[index][0])
            continue
        amount = item_amount.search(text)
        detail_weight = SPLIT_WEIGHT.fullmatch(text) or WALMART_WEIGHT.fullmatch(text)
        if detail_weight:
            if result["items"]:
                previous = result["items"][-1]
                if (
                    previous["unit"] == "each"
                    and previous["quantity"] == "1"
                    and previous["source_rows"][-1] == row_index - 1
                ):
                    previous["quantity"], previous["unit"] = matched_weight(
                        detail_weight, previous["price_cents"]
                    )
                    previous["source_rows"].append(row_index)
                    previous["source_text"].append(text)
                    continue
            if pending_row == row_index - 1:
                pending_weight = detail_weight
            continue
        if not amount:
            if smiths and text.upper() in SMITHS_MARKERS:
                continue
            code_match = ITEM_CODE.search(text)
            candidate = ITEM_CODE.sub("", text).strip()
            candidate = re.sub(r"(?:^|\s+)F{1,3}$", "", candidate).strip()
            if re.search(r"[A-Z]", candidate, re.IGNORECASE) and not EXCLUDE.search(
                candidate
            ):
                pending_name = candidate
                pending_code = code_match.group().rstrip("F") if code_match else ""
                pending_confidence = row_confidence
                pending_row = row_index
                pending_weight = None
            continue
        if EXCLUDE.search(text) or DATE.search(text):
            continue
        name = text[: amount.start()].strip(" .:-$")
        code_match = ITEM_CODE.search(name)
        item_code = code_match.group().rstrip("F") if code_match else ""
        name = ITEM_CODE.sub("", name).strip()
        name = re.sub(r"(?:^|\s+)F{1,3}$", "", name).strip()
        quantity = "1"
        unit = "each"
        inline_weight = SPLIT_WEIGHT.search(name) or WALMART_WEIGHT.search(name)
        if not inline_weight and pending_row == row_index - 1:
            inline_weight = BARE_POUND_WEIGHT.fullmatch(name)
        if inline_weight:
            name = name[: inline_weight.start()].strip()
        weight = inline_weight or (
            pending_weight if pending_row == row_index - 2 else None
        )
        count = QUANTITY_DETAIL.fullmatch(name)
        adjacent_item = pending_row == row_index - 1
        smiths_price = smiths and (
            adjacent_item
            or (pending_row == row_index - 2 and rows[row_index - 1][0].upper() == "FV")
        )
        standalone_price = item_amount.fullmatch(text) is not None
        if count and not (pending_code and adjacent_item):
            continue
        if standalone_price and not (
            smiths_price
            or (pending_code and adjacent_item)
            or (weight and pending_name)
        ):
            continue
        uses_pending = bool(
            pending_name
            and (count or standalone_price or (weight and not name and adjacent_item))
        )
        if uses_pending:
            name = pending_name
            item_code = pending_code
            if count:
                quantity = count.group(1)
            if pending_confidence is not None:
                row_confidence = (
                    min(row_confidence, pending_confidence)
                    if row_confidence is not None
                    else pending_confidence
                )
        if not name or not re.search(r"[A-Z]", name, re.IGNORECASE):
            continue
        price_cents = _cents(amount.group(1))
        if weight and (inline_weight or uses_pending):
            quantity, unit = matched_weight(weight, price_cents)
        sources = (
            list(range(pending_row, row_index + 1)) if uses_pending else [row_index]
        )
        result["items"].append(
            {
                "raw_name": name[:200],
                "item_code": item_code,
                "name": name[:200],
                "category": "Uncategorized",
                "quantity": quantity,
                "unit": unit,
                "price_cents": price_cents,
                "ocr_confidence": row_confidence,
                "source_rows": sources,
                "source_text": [rows[index][0] for index in sources],
            }
        )
        pending_name = ""
        pending_code = ""
        pending_confidence = None
        pending_row = -1
        pending_weight = None
    if smiths:
        _recover_smiths_items(rows[:item_end], first_purchase, result["items"])
    missing = _unpriced_coded_items(
        [text for text, _ in rows] if smiths else texts, result["items"]
    )
    for item in [*missing, *result["items"]]:
        if smiths:
            item["ocr_order"] = item["source_rows"][0]
            continue
        name = str(item["raw_name"]).casefold()
        item["ocr_order"] = next(
            (index for index, text in enumerate(texts) if name in text.casefold()),
            len(texts),
        )
    result["items"] = sorted(
        [*missing, *result["items"]], key=lambda item: item["ocr_order"]
    )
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
        subtotal, tax, total = map(_cents, split_summary.groups())
        if subtotal + tax == total:
            if [text for text, _ in rows] == texts and re.search(
                r"\bWALMART\b", " ".join(texts[:8]), re.IGNORECASE
            ):
                _match_preceding_prices(result["items"], rows, subtotal, AMOUNT)
            baseline_total = sum(item["price_cents"] or 0 for item in result["items"])
            if baseline_total != subtotal:
                items = _split_priced_items(lines, texts, source_indexes)
                if items and sum(item["price_cents"] for item in items) == subtotal:
                    result.update(
                        items=items,
                        subtotal_cents=subtotal,
                        tax_cents=tax,
                        total_cents=total,
                    )
    item_sum = sum(item["price_cents"] or 0 for item in result["items"])
    if result["total_cents"] is None or result["total_cents"] < item_sum:
        candidates = _printed_totals(texts) | _printed_totals(
            [text for text, _ in rows]
        )
        viable = {value for value in candidates if value >= item_sum}
        tax = result["tax_cents"]
        if tax is not None and item_sum + tax in viable:
            result["total_cents"] = item_sum + tax
        elif len(viable) == 1:
            result["total_cents"] = viable.pop()
    if payment_total is not None and result["total_cents"] is None:
        result["total_cents"] = payment_total
    return result


def _smiths_item_rows(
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


def _recover_smiths_items(
    rows: list[tuple[str, float | None]],
    first_purchase: int,
    items: list[dict[str, Any]],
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
            price = _cents(amount.group(1))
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


def _parse_costco_rows(
    rows: list[tuple[str, float | None]],
) -> dict[str, Any]:
    """Extract Costco line items and the printed purchase summary.

    Parameters
    ----------
    rows : list[tuple[str, float | None]]
        Grouped OCR rows with optional confidence scores.

    Returns
    -------
    dict[str, Any]
        Editable items with source evidence and any printed summary amounts.
    """
    fields = {
        "SUBTOTAL": "subtotal_cents",
        "TAX": "tax_cents",
        "TRX": "tax_cents",
        "TX": "tax_cents",
        "TOTAL": "total_cents",
        "TOTAL TAX": "tax_cents",
    }
    items: list[dict[str, Any]] = []
    summary: dict[str, int] = {}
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
                summary.setdefault(field, _cents(amount.group(1)))
            continue
        if summary_started:
            continue
        item = COSTCO_ITEM.fullmatch(label)
        if not item or not re.search(r"[A-Z]", item["name"], re.IGNORECASE):
            continue
        # Grid-style street addresses can start with a four-digit number.
        if not prices_started and not amount and ADDRESS.fullmatch(text):
            continue
        sources = [index]
        # A skewed line can put the marked price above its item code.
        previous_source = items[-1]["source_rows"][-1] if items else -1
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
                "price_cents": _cents(amount.group(1)) if amount else None,
                "ocr_confidence": min(known_scores, default=None),
                "ocr_order": index,
                "source_rows": sources,
                "source_text": [rows[source][0] for source in sources],
            }
        )
    subtotal = summary.get("subtotal_cents")
    if subtotal is None and summary_started:
        for index, (text, _) in enumerate(rows):
            if index and text.upper() == "SUBTOTAL":
                preceding_amount = COSTCO_AMOUNT.fullmatch(rows[index - 1][0])
                tax = summary.get("tax_cents")
                total = summary.get("total_cents")
                if (
                    preceding_amount
                    and tax is not None
                    and total == _cents(preceding_amount[1]) + tax
                ):
                    subtotal = summary["subtotal_cents"] = _cents(preceding_amount[1])
                break
    if subtotal is not None:
        _match_preceding_prices(items, rows, subtotal, COSTCO_AMOUNT)
    return {"items": items, **summary}


def _match_preceding_prices(
    items: list[dict[str, Any]],
    rows: list[tuple[str, float | None]],
    subtotal: int,
    amount_pattern: re.Pattern[str],
) -> None:
    """Apply a complete, subtotal-validated assignment of preceding prices.

    Parameters
    ----------
    items : list[dict[str, Any]]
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
        if not item["item_code"] or not sources:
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
        price_index = label - 1
        while price_index >= 0 and re.fullmatch(r"[A-Z]", rows[price_index][0]):
            price_index -= 1
        if price_index < 0 or consumed.intersection((price_index, label)):
            return
        amount = amount_pattern.fullmatch(rows[price_index][0])
        if amount is None:
            return
        price = _cents(amount[1])
        replacements.append((item, price_index, label, price))
        assigned_total += price
        consumed.update((price_index, label))
    if assigned_total != subtotal:
        return
    for item, price_index, label, price in replacements:
        sources = [price_index, label]
        scores = [score for index in sources if (score := rows[index][1]) is not None]
        item.update(
            price_cents=price,
            source_rows=sources,
            source_text=[rows[index][0] for index in sources],
            ocr_confidence=min(scores, default=None),
        )


def _printed_totals(texts: list[str]) -> set[int]:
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
            totals.add(_cents(amount.group(1)))
        elif TOTAL_LABEL.fullmatch(text) and index + 1 < len(texts):
            following = AMOUNT.fullmatch(texts[index + 1])
            if following:
                totals.add(_cents(following.group(1)))
    return totals


def _split_priced_items(
    lines: list[dict[str, Any]], texts: list[str], source_indexes: list[int]
) -> list[dict[str, Any]]:
    """Pair standalone flagged prices with adjacent names and product codes.

    Parameters
    ----------
    lines : list[dict[str, Any]]
        Original OCR lines with optional confidence scores.
    texts : list[str]
        Nonempty OCR text fragments in reading order.
    source_indexes : list[int]
        Original OCR line index of each text fragment.

    Returns
    -------
    list[dict[str, Any]]
        Candidate items for validation against the printed subtotal.
    """
    items: list[dict[str, Any]] = []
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
        price_cents = _cents(price[1])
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


def _positioned_summary(lines: list[dict[str, Any]]) -> dict[str, int]:
    """Recover summary amounts from OCR boxes with staggered label rows.

    Parameters
    ----------
    lines : list[dict[str, Any]]
        OCR text boxes with optional positions.

    Returns
    -------
    dict[str, int]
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
            amounts.append((y, x, _cents(amount.group(1))))
    totals = [label for label in labels if label[2].startswith("TOTAL")]
    if not totals:
        return {}
    total_label = max(totals)
    nearby = [
        amount
        for amount in amounts
        if amount[1] > total_label[1] + 80 and abs(amount[0] - total_label[0]) <= 30
    ]
    result: dict[str, int] = {}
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


def _unpriced_coded_items(
    texts: list[str], parsed_items: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Surface named coded items whose price could not be read safely.

    Parameters
    ----------
    texts : list[str]
        OCR lines in reading order.
    parsed_items : list[dict[str, Any]]
        Items already paired with prices.

    Returns
    -------
    list[dict[str, Any]]
        Additional review items with blank prices.
    """
    known_codes = {item["item_code"] for item in parsed_items if item["item_code"]}
    known_names = {item["raw_name"].casefold() for item in parsed_items}
    missing: list[dict[str, Any]] = []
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


def _group_rows(lines: list[dict[str, Any]]) -> list[tuple[str, float | None]]:
    """Join OCR boxes printed on the same horizontal receipt row.

    Parameters
    ----------
    lines : list[dict[str, Any]]
        OCR boxes with optional four-point positions.

    Returns
    -------
    list[tuple[str, float | None]]
        Text rows and their lowest available OCR score in reading order.
    """
    positioned: list[tuple[float, float, str, float | None]] = []
    heights: list[float] = []
    unpositioned: list[tuple[str, float | None]] = []
    for line in lines:
        value = str(line.get("text", "")).strip()
        if not value:
            continue
        score_value = line.get("confidence")
        score = (
            round(float(score_value), 4)
            if isinstance(score_value, (int, float))
            and not isinstance(score_value, bool)
            and 0 <= score_value <= 1
            else None
        )
        box = line.get("box")
        if not isinstance(box, list) or not box:
            unpositioned.append((value, score))
            continue
        try:
            y = sum(float(point[1]) for point in box) / len(box)
            x = min(float(point[0]) for point in box)
            height = max(float(point[1]) for point in box) - min(
                float(point[1]) for point in box
            )
        except (IndexError, TypeError, ValueError):
            unpositioned.append((value, score))
            continue
        positioned.append((y, x, value, score))
        if height > 0:
            heights.append(height)
    if not positioned:
        return unpositioned
    positioned.sort()
    heights.sort()
    row_tolerance = (
        min(24.0, max(8.0, heights[len(heights) // 2] * 0.65)) if heights else 24.0
    )
    groups: list[list[tuple[float, float, str, float | None]]] = []
    for entry in positioned:
        if not groups or entry[0] - groups[-1][0][0] > row_tolerance:
            groups.append([entry])
        else:
            groups[-1].append(entry)
    rows = []
    for group in groups:
        ordered = sorted(group, key=lambda item: item[1])
        scores = [score for _, _, _, score in ordered if score is not None]
        rows.append(
            (
                " ".join(value for _, _, value, _ in ordered),
                min(scores) if scores else None,
            )
        )
    return rows + unpositioned


def _cents(value: str) -> int:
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
