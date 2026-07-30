"""OCR fallback for the vector-text trap.

Vector-only and raster pages have no trustworthy native text. We rasterize at 4x
(~288 dpi), run tesseract's ``image_to_data`` for word-level boxes + per-word
confidence, and convert the pixel boxes back to PDF points by dividing by the
render scale. Every span is tagged ``source="ocr"`` with a fractional confidence
so downstream layers can never mistake it for clean native text.
"""

from __future__ import annotations

import fitz

try:
    import pytesseract
    from pytesseract import Output
    from PIL import Image

    _OCR_AVAILABLE = True
except Exception:  # pragma: no cover - environment guard
    _OCR_AVAILABLE = False

from ..models import BBox, TextSpan


def ocr_page(page, scale: int = 4) -> list[TextSpan]:
    """OCR ``page`` and return positioned ``TextSpan``s in PDF points.

    ``scale`` is the PyMuPDF render matrix factor (4 ~= 288 dpi). Pixel boxes are
    divided by ``scale`` to return to PDF coordinate space. Confidence is
    tesseract's per-word conf / 100 (clamped to [0, 1]); words with conf < 0 (no
    confidence / non-text) are dropped.
    """
    if not _OCR_AVAILABLE:
        return []

    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)

    try:
        data = pytesseract.image_to_data(img, output_type=Output.DICT)
    except Exception:  # pragma: no cover - tesseract binary missing/broken
        return []

    spans: list[TextSpan] = []
    n = len(data["text"])
    for i in range(n):
        text = (data["text"][i] or "").strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if conf < 0:
            continue

        x = float(data["left"][i]) / scale
        y = float(data["top"][i]) / scale
        w = float(data["width"][i]) / scale
        h = float(data["height"][i]) / scale

        spans.append(
            TextSpan(
                text=text,
                bbox=BBox(x0=x, y0=y, x1=x + w, y1=y + h),
                source="ocr",
                confidence=max(0.0, min(1.0, conf / 100.0)),
            )
        )
    return spans
