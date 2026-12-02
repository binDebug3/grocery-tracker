"""Evaluate the Walmart v2 receipt rules on saved OCR."""

from typing import Any

from . import shared_v2


def evaluate(lines: list[dict[str, Any]]) -> dict[str, Any]:
    """Apply this store's receipt rules.

    Parameters
    ----------
    lines : list[dict[str, Any]]
        OCR fragments with optional boxes and confidence.

    Returns
    -------
    dict[str, Any]
        Suggested header, summary, and item fields with item provenance.
    """
    return shared_v2.evaluate(lines, "walmart")
