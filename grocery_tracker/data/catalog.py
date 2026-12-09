"""Look up grocery product codes without sharing receipt or household data."""

from __future__ import annotations

import re
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

SIZE_WORDS = {"oz", "lb", "lbs", "g", "kg", "ml", "l", "ct", "count", "pack"}
FILLER_WORDS = {"the", "of", "with", "and", "original", "flavor", "flavoured"}


def barcode_candidates(code: str) -> list[str]:
    """Return a printed GTIN and one check-digit repair candidate.

    Parameters
    ----------
    code : str
        OCR product code.

    Returns
    -------
    list[str]
        Candidate barcodes, with the printed code first.
    """
    if not code.isdigit() or len(code) not in (12, 13, 14):
        return []
    digits = [int(digit) for digit in code]
    check = (10 - (3 * sum(digits[-2::-2]) + sum(digits[-3::-2])) % 10) % 10
    candidates = [code] if check == digits[-1] else [code, f"{code[:-1]}{check}"]
    return list(
        dict.fromkeys(
            padded
            for candidate in candidates
            for padded in (candidate, candidate.zfill(13), candidate.zfill(14))
        )
    )


def lookup_products(data_dir: Path, printed_code: str) -> list[dict[str, str]]:
    """Read matching codes from an imported local catalog snapshot.

    Parameters
    ----------
    data_dir : Path
        Service-owned data directory.
    printed_code : str
        OCR product code.

    Returns
    -------
    list[dict[str, str]]
        Local candidate products, or an empty list before import.
    """
    path = data_dir / "catalog.sqlite"
    codes = barcode_candidates(printed_code)
    if not path.is_file() or not codes:
        return []
    placeholders = ",".join("?" for _ in codes)
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT code, source, name, short_name, generic_name, brand, quantity "
            f"FROM products WHERE code IN ({placeholders})",
            codes,
        ).fetchall()
    return [dict(row) for row in rows]


def short_name(product: dict[str, str]) -> str:
    """Reduce a catalog name to a concise editable receipt label.

    Parameters
    ----------
    product : dict[str, str]
        Catalog name fields.

    Returns
    -------
    str
        One- to three-word label.
    """
    candidate = product.get("short_name", "").strip() or product["name"]
    candidate = re.sub(r"^great\s+value\s+", "", candidate, flags=re.IGNORECASE)
    brand = product.get("brand", "").split(",", 1)[0].strip()
    if brand and candidate.casefold().startswith(f"{brand.casefold()} "):
        candidate = candidate[len(brand) :].strip()
    if "," in candidate:
        head, tail = candidate.split(",", 1)
        candidate = f"{tail} {head}"
    words = re.findall(r"[\w'-]+", candidate)
    useful = [
        word
        for word in words
        if word.casefold() not in FILLER_WORDS | {"enriched", "product"}
        and word.casefold() not in SIZE_WORDS
        and not word.isdigit()
    ]
    result = " ".join(useful[:3]) or " ".join(words[:3])
    return result.title() if result.isupper() else result


def readable_printed_name(raw_name: str) -> str | None:
    """Expand a few unambiguous receipt abbreviations for review.

    Parameters
    ----------
    raw_name : str
        Printed item description.

    Returns
    -------
    str | None
        Short readable name, or None if interpretation is uncertain.
    """
    normalized = re.sub(r"(?<=[A-Z])0(?=[A-Z])", "O", raw_name.upper())
    if re.fullmatch(r"BNLS\s+CK\s+BRST", normalized):
        return "Chicken breasts"
    if re.match(r"^GV\s+BRANFLAKE\b", normalized):
        return "Bran flakes"
    if re.fullmatch(r"GV\s*CORNSTARCH", normalized):
        return "Cornstarch"
    if re.fullmatch(r"STO\s+CRT\s+BABY\s+ORGNC(?:\s*FV)?", normalized):
        return "Organic baby carrots"
    return None


def _is_abbreviation(token: str, word: str) -> bool:
    """Check whether a short token follows a word's letter order.

    Parameters
    ----------
    token : str
        Printed abbreviation.
    word : str
        Catalog word.

    Returns
    -------
    bool
        Whether the token has matching endpoints and ordered letters.
    """
    if len(token) < 3 or len(word) < len(token) + 2:
        return False
    if token[0] != word[0] or token[-1] != word[-1]:
        return False
    letters = iter(word)
    return all(char in letters for char in token)


def name_match_score(raw_name: str, product: dict[str, str]) -> float:
    """Score whether a printed abbreviation supports a catalog identity.

    Parameters
    ----------
    raw_name : str
        Printed receipt description.
    product : dict[str, str]
        Catalog name fields.

    Returns
    -------
    float
        Fraction of informative printed tokens corroborated by the catalog.
    """
    normalized = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", raw_name.casefold())
    printed = re.findall(r"[a-z]+|\d+", normalized)
    printed = [word for word in printed if word not in SIZE_WORDS and len(word) > 1]
    if not printed:
        return 0.0
    text = " ".join(
        product.get(field, "")
        for field in ("name", "short_name", "generic_name", "brand", "quantity")
    ).casefold()
    words = re.findall(r"[a-z]+|\d+", text)
    initials = {
        "".join(word[0] for word in words[start : start + size])
        for start in range(len(words))
        for size in range(2, 5)
    }
    matched = 0
    for token in printed:
        if token.isdigit():
            matched += token in words
        elif (
            any(word.startswith(token) for word in words)
            or token in initials
            or any(_is_abbreviation(token, word) for word in words)
            or len(token) >= 3
            and any(SequenceMatcher(None, token, word).ratio() >= 0.8 for word in words)
        ):
            matched += 1
    return matched / len(printed)


def catalog_candidate(
    raw_name: str, printed_code: str, products: list[dict[str, str]]
) -> dict[str, Any] | None:
    """Find a plausible name without discarding useful receipt detail.

    Parameters
    ----------
    raw_name : str
        Printed item label.
    printed_code : str
        OCR product code.
    products : list[dict[str, str]]
        Cached candidate products with code and source fields.

    Returns
    -------
    dict[str, Any] | None
        Candidate name and provenance when at least half the text agrees.
    """
    ranked = sorted(
        ((name_match_score(raw_name, product), product) for product in products),
        key=lambda pair: (
            pair[0],
            pair[1].get("code") == printed_code,
            pair[1].get("source") == "open_food_facts",
        ),
        reverse=True,
    )
    if not ranked:
        return None
    score, product = ranked[0]
    name = short_name(product)
    receipt_words = set(re.findall(r"[a-z]+", raw_name.casefold()))
    catalog_words = set(re.findall(r"[a-z]+", name.casefold()))
    less_specific = catalog_words < receipt_words and all(
        len(word) >= 4 for word in receipt_words
    )
    if score < 0.5 or name.casefold() == raw_name.casefold() or less_specific:
        return None
    return {
        "name": name,
        "source": product["source"],
        "matched_code": product["code"],
        "score": round(score, 2),
    }


def best_catalog_name(
    raw_name: str, printed_code: str, products: list[dict[str, str]]
) -> dict[str, Any] | None:
    """Automatically use only a strongly corroborated candidate.

    Parameters
    ----------
    raw_name : str
        Printed item label.
    printed_code : str
        OCR product code.
    products : list[dict[str, str]]
        Local candidate products.

    Returns
    -------
    dict[str, Any] | None
        Strong candidate, otherwise None.
    """
    candidate = catalog_candidate(raw_name, printed_code, products)
    if candidate is None:
        return None
    threshold = 0.67 if candidate["matched_code"] == printed_code else 0.75
    return candidate if candidate["score"] >= threshold else None


def enrich_receipt(data_dir: Path, receipt_id: str) -> None:
    """Mark locally indexed product names ready for review.

    Parameters
    ----------
    data_dir : Path
        Service-owned data directory.
    receipt_id : str
        Receipt to enrich.
    """
    from grocery_tracker.data import store

    with store.connect(data_dir) as connection:
        receipt = store.get_receipt(connection, receipt_id)
        if receipt is None or receipt["status"] == "confirmed":
            return
        suggestions = receipt.get("suggestions")
        if not suggestions:
            return
        store.set_catalog_status(connection, receipt_id, "processing")
    try:
        for item in suggestions["items"][:30]:
            if item["item_code"]:
                lookup_products(data_dir, item["item_code"])
        with store.connect(data_dir) as connection:
            store.set_catalog_status(connection, receipt_id, "complete")
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
        with store.connect(data_dir) as connection:
            store.set_catalog_status(connection, receipt_id, "failed")
