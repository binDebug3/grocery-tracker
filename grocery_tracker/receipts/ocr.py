"""Recognize receipt text locally while preserving line-level evidence."""

from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

from grocery_tracker.receipts.receipt_types import OCRLine


def extract_lines(image_path: Path) -> tuple[str, list[OCRLine]]:
    """Extract positioned text lines from one stored receipt image.

    Parameters
    ----------
    image_path : Path
        Original uploaded receipt image.

    Returns
    -------
    tuple[str, list[OCRLine]]
        Engine version and recognized lines in reading order.
    """
    import numpy as np  # type: ignore[import-not-found]
    from PIL import Image, ImageOps  # type: ignore[import-not-found]
    from rapidocr import RapidOCR  # type: ignore[import-not-found]

    if image_path.suffix.lower() == ".heic":
        from pillow_heif import register_heif_opener  # type: ignore[import-not-found]

        register_heif_opener()

    with Image.open(image_path) as source:
        pixels = np.asarray(ImageOps.exif_transpose(source).convert("RGB"))

    result = RapidOCR()(pixels)
    boxes = result.boxes if result.boxes is not None else []
    texts = result.txts if result.txts is not None else []
    scores = result.scores if result.scores is not None else []
    lines: list[OCRLine] = [
        {
            "text": str(text),
            "confidence": round(float(score), 4),
            "box": box.tolist(),
        }
        for box, text, score in zip(boxes, texts, scores)
    ]
    return version("rapidocr"), lines
