"""Suggest broad grocery categories from recognizable product words."""

from __future__ import annotations

import re

PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Snacks & sweets",
        (
            r"\b(?:rkt|rice krispies treats|candy|chocolate|chocola|fudge|cookies?|brownies?)\b",
        ),
    ),
    (
        "Meat",
        (
            r"\b(?:ground beef|beef|chicken|pork|ham|turkey|bacon|sausage)\b",
            r"\b(?:bnls\s+ck\s+brst|\d{2}\s+gb\s+r)\b",
        ),
    ),
    (
        "Pantry",
        (
            r"\b(?:corn\s*starch|garlic powder|onion powder|tomato paste|ketchup|pasta sauce|lentils?)\b",
            r"\b(?:sqz garlic|lemon juice)\b",
        ),
    ),
    (
        "Vegetables",
        (
            r"\b(?:salad|brussel\w*|sprouts?|cucumbers?|peppers?|celery|zucchini|carrots?|onions?|potatoes?)\b",
            r"\b(?:red|green|yellow|orange)\s+bell\b",
            r"\bcry\s+stalk\b",
        ),
    ),
    (
        "Fruit",
        (r"\b(?:apples?|bananas?|berries|oranges?|grapes?|peaches?|hcrisp)\b",),
    ),
    (
        "Grains",
        (
            r"\b(?:pasta|macaroni|elbows?|rice|bread|pita|bran\s*flakes?|cereal|oats?)\b",
        ),
    ),
    (
        "Eggs",
        (r"\b(?:eggs?|\d{1,2}\s+lg\s+aa)\b",),
    ),
    (
        "Dairy",
        (r"\b(?:milk|cheese|yogurt|cream|butter)\b",),
    ),
    (
        "Beverages",
        (r"\b(?:soda|coffee|tea|juice|water)\b",),
    ),
    (
        "Household",
        (r"\b(?:detergent|dishwasher|dish soap|laundry|cascade)\b",),
    ),
)


def suggest_category(raw_name: str, catalog_name: str = "") -> str | None:
    """Choose a broad category only when a recognizable term is present.

    Parameters
    ----------
    raw_name : str
        Printed receipt item description.
    catalog_name : str
        Corroborated full catalog name, when available.

    Returns
    -------
    str | None
        Suggested category, or None when the item remains ambiguous.
    """
    raw = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", raw_name.casefold())
    texts = (raw, catalog_name.casefold()) if catalog_name else (raw,)
    for category, patterns in PATTERNS:
        if any(re.search(pattern, text) for text in texts for pattern in patterns):
            return category
    return None
