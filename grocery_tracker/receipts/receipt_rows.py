"""Group OCR tokens into receipt rows."""

from __future__ import annotations

from grocery_tracker.receipts.receipt_types import ReceiptEvidence

type ReceiptRow = tuple[str, float | None]


def group_rows(lines: ReceiptEvidence) -> list[tuple[str, float | None]]:
    """Join OCR boxes printed on the same horizontal receipt row.

    Parameters
    ----------
    lines : ReceiptEvidence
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
