"""BOM row extraction for the MAIN and FAB templates.

Strategy (both templates): locate the header, derive column x-bands from the
header label positions, cluster the data words into rows by their y, and assign
each word to a column by which x-band its center falls in. Every emitted
``BomRow`` carries a ``bbox`` and per-cell bbox so a rule finding can be drawn.

Empty pre-numbered template rows: the MAIN template ships with blank rows that
still print their item number (per corpus 8601-011-CG: items 1-19 populated, the
rest blank). We KEEP such rows — a row that has an item integer in the item band
but no other data is emitted with ``row_no`` set and empty cells — so a later
sequential-item rule can verify the numbering is unbroken. Truly empty rows with
no printed number produce no words and are simply absent.

The MAIN description column is a trap: its header label is centred far to the
right of where the left-aligned description text actually begins, so the
description band's LEFT edge is taken from the U/M header's right edge, not from
the DESCRIPTION label's x. The FAB band derivation is coarser (best-effort) and
that template may legitimately fall back to NEEDS_REVIEW upstream.
"""

from __future__ import annotations

import re

from ..models import BomRow, Cell, TemplateFamily
from ._layout import Word, group_lines, load_words, union_bbox

_PAD = 4.0
_PARTNO_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-./]{2,}")
_TB_STOP_WORDS = {"CUST:", "CUST", "SCALE", "ISS.", "ISS", "PROJECT", "REVISION", "CUSTOMER"}


def _pick(words: list[Word], lo: float, hi: float) -> list[Word]:
    return [w for w in words if lo <= w.cx < hi]


def _cell_from(words: list[Word]) -> Cell:
    words = sorted(words, key=lambda w: w.x0)
    val = " ".join(w.text for w in words).strip()
    return Cell(value=val or None, bbox=union_bbox(words), confidence=1.0)


# --------------------------------------------------------------------------- #
# MAIN template
# --------------------------------------------------------------------------- #
# The words that actually make up the MAIN header row. Anything else that got
# grouped onto the same line is drawing content, not header.
_MAIN_HEADER_LABELS = {"#", "A/S/M", "QTY.", "QTY", "U/M", "DESCRIPTION",
                       "DWG.", "DWG", "OR", "PART", "No.", "NO.", "NO",
                       "EQUIPMENT", "TAG"}


def _find_main_header(lines):
    for ln in lines:
        up = ln.text.upper()
        if "DESCRIPTION" in up and ("A/S/M" in up or "#" in ln.text):
            return ln
    return None


def _header_bottom(header) -> float:
    """Bottom edge of the header LABELS, ignoring anything else on that line.

    Line grouping is purely geometric, so a dimension callout printed in the
    drawing beside the BOM ("27\"") joins the header line and drags its y1 down
    past the first data row. On 8601-011-CF that silently deleted BOM row 1 and
    the sequence rule then reported "Item number(s) 1 are missing" - a false
    accusation on a correct drawing, in the very first production run.
    """
    label_ys = [w.y1 for w in header.words
                if w.text.upper().strip() in _MAIN_HEADER_LABELS]
    return max(label_ys) if label_ys else header.y1


def extract_main_bom(page) -> list[BomRow]:
    words = load_words(page)
    lines = group_lines(words)
    header = _find_main_header(lines)
    if header is None:
        return []

    # Anchor x's from the header labels.
    hx: dict[str, Word] = {}
    for w in header.words:
        t = w.text.upper()
        if t == "#":
            hx["item"] = w
        elif t == "A/S/M":
            hx["asm"] = w
        elif t.startswith("QTY"):
            hx["qty"] = w
        elif t == "U/M":
            hx["um"] = w
        elif t == "DESCRIPTION":
            hx["desc"] = w
        elif t == "DWG.":
            hx["dwg"] = w
        elif t == "EQUIPMENT":
            hx["equip"] = w
    # Require the essential columns.
    if not all(k in hx for k in ("item", "asm", "qty", "um", "desc", "dwg")):
        return []

    has_equip = "equip" in hx
    # Column bands (left inclusive, right exclusive), by center.
    # The description LEFT edge comes from the U/M header's right edge, not the
    # DESCRIPTION label (which is centred far to the right of the text).
    desc_left = hx["um"].x1 + _PAD
    desc_partno = (hx["desc"].x1 + hx["dwg"].x0) / 2
    if has_equip:
        # part_no header is "DWG. or PART No."; split at the EQUIPMENT label.
        partno_end = hx["equip"].x0 - _PAD
    else:
        partno_end = float("inf")

    bands = {
        "item": (hx["item"].x0 - _PAD, hx["asm"].x0 - _PAD),
        "asm": (hx["asm"].x0 - _PAD, hx["qty"].x0 - _PAD),
        "qty": (hx["qty"].x0 - _PAD, hx["um"].x0 - _PAD),
        "um": (hx["um"].x0 - _PAD, desc_left),
        "description": (desc_left, desc_partno),
        "part_no": (desc_partno, partno_end),
    }
    if has_equip:
        bands["equipment_tag"] = (partno_end, float("inf"))

    left_lo = bands["item"][0]
    right_hi = hx["equip"].x1 + 200 if has_equip else hx["dwg"].x0 + 200

    # Candidate data words: inside the BOM x-window, below the header.
    cand = [w for w in words
            if left_lo <= w.cx <= right_hi and w.y0 > _header_bottom(header) - 1]
    data_lines = group_lines(cand)
    data_lines.sort(key=lambda ln: ln.y0)

    rows: list[BomRow] = []
    misses = 0
    for ln in data_lines:
        if any(w.text.upper().rstrip(":.") in {s.rstrip(":.") for s in _TB_STOP_WORDS} for w in ln.words):
            break
        cells: dict[str, Cell] = {}
        for key, (lo, hi) in bands.items():
            ws = _pick(ln.words, lo, hi)
            if ws:
                cells[key] = _cell_from(ws)

        item_val = cells.get("item")
        item_int = None
        if item_val and item_val.value and item_val.value.isdigit():
            item_int = int(item_val.value)
        partno_ok = bool(cells.get("part_no") and cells["part_no"].value)

        qualifies = item_int is not None or partno_ok
        if not qualifies:
            if rows:
                misses += 1
                if misses >= 4:
                    break
            continue
        misses = 0
        rows.append(BomRow(row_no=item_int, cells=cells, bbox=union_bbox(ln.words)))

    return rows


# --------------------------------------------------------------------------- #
# FAB template (QR-4.04.16) — best-effort; coarse bands.
# --------------------------------------------------------------------------- #
# A FAB item number is either an assembly header ("A", "A5", "JB2", "EA2") or a
# sub-item under one ("A.0100", "AA.01", "CF.12"). Anything else that lands in
# the ITEM NO band is drawing text, not an item number.
_FAB_ITEM_RE = re.compile(r"[A-Z]{1,3}\d{0,2}(?:\.\d{2,4})?")

# The FAB form ends with a signature/approval block. Its lines fall inside the
# BOM's x-window, so without a stop the extractor scrapes the company address and
# "Drawn By:" lines as BOM rows. On 8601-021F that produced SIX junk rows on a
# page with no bill of material at all, which then tripped the "item numbers not
# readable" penalty and pushed a good page to NEEDS_REVIEW.
_FAB_FOOTER_MARKERS = (
    "THE CALVERT COMPANY", "DRAWN BY", "CHECKED BY", "APPROVED BY",
    "ISSUE NUMBER", "P.O. NUMBER", "END USER", "CUSTOMER:",
    "CERTIFIED FOR", "QR-4.04.16",
)


def _is_fab_footer(line_text: str) -> bool:
    up = " ".join(line_text.upper().split())
    return any(m in up for m in _FAB_FOOTER_MARKERS)
def extract_fab_bom(page) -> list[BomRow]:
    words = load_words(page)
    lines = group_lines(words)

    rev = dwgpart = desc = item = None
    header_y1 = None
    for w in words:
        t = w.text.upper()
        if t == "REV" and rev is None:
            rev = w
        elif t == "DWG/PART" and dwgpart is None:
            dwgpart = w
        elif t == "DESCRIPTION" and desc is None:
            desc = w
        elif t == "ITEM" and item is None:
            item = w
    if not (dwgpart and desc):
        return []
    header_y1 = max(w.y1 for w in (rev, dwgpart, desc) if w is not None)

    partno_lo = dwgpart.x0 - _PAD
    partno_hi = dwgpart.x1 + 10  # excludes the ASM/ITEM columns to its right
    rev_lo = (rev.x0 - _PAD) if rev is not None else (partno_lo - 30)
    rev_hi = partno_lo
    # Description text begins well left of its centred label.
    desc_lo = desc.x0 - 60
    desc_hi = desc.x0 + 120

    bands = {"rev": (rev_lo, rev_hi), "part_no": (partno_lo, partno_hi), "description": (desc_lo, desc_hi)}

    # ITEM NO column ("A.0100", "A5.01", "AA.01"). Previously dropped entirely,
    # which is why every FAB row had row_no=None and the sequence rule examined
    # zero rows while still reporting an affirmative PASS. It sits between the
    # ASM BLD column and the description.
    if item is not None:
        bands["item_no"] = (item.x0 - 12, min(item.x0 + 32, desc_lo))

    cand = [w for w in words if rev_lo - 5 <= w.cx <= desc_hi and w.y0 > header_y1 + 1]
    data_lines = group_lines(cand)
    data_lines.sort(key=lambda ln: ln.y0)

    rows: list[BomRow] = []
    misses = 0
    for ln in data_lines:
        # Skip the "*CAL8601N141*" job-marker line and DJ# annotation lines.
        joined = ln.text.strip()
        if joined.startswith("*") or joined.upper().startswith("DJ#"):
            continue
        # The signature block ends the bill of material. Everything below it is
        # form furniture, not rows.
        if _is_fab_footer(joined):
            break
        cells: dict[str, Cell] = {}
        for key, (lo, hi) in bands.items():
            ws = _pick(ln.words, lo, hi)
            if ws:
                cells[key] = _cell_from(ws)
        # The item band can catch a dimension that starts near the column edge
        # (e.g. '27 3/8"'). Only a real item number stays.
        it = cells.get("item_no")
        if it is not None and not (it.value and _FAB_ITEM_RE.fullmatch(it.value.strip())):
            del cells["item_no"]
        partno_ok = bool(cells.get("part_no") and cells["part_no"].value and _PARTNO_RE.search(cells["part_no"].value))
        desc_ok = bool(cells.get("description") and cells["description"].value)
        if not (partno_ok or desc_ok):
            if rows:
                misses += 1
                if misses >= 5:
                    break
            continue
        misses = 0
        rows.append(BomRow(row_no=None, cells=cells, bbox=union_bbox(ln.words)))

    return rows


def extract_bom(page, template: TemplateFamily) -> list[BomRow]:
    if template is TemplateFamily.MAIN:
        return extract_main_bom(page)
    if template is TemplateFamily.FAB:
        return extract_fab_bom(page)
    return []
