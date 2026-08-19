"""Title-block field extraction for the MAIN and FAB templates.

Every field is located by finding its LABEL text and reading the adjacent value
cell (right on the same line, or the line directly below) — never by absolute
coordinate, because the A-size / C-size / portrait pages differ in size. Each
field becomes a ``Cell{value, bbox, confidence, source}`` so markup can draw a
box on any value a rule flags.
"""

from __future__ import annotations

import re

from ..models import Cell, TemplateFamily
from ._layout import (
    Word,
    find_all_labels,
    find_label,
    group_lines,
    join,
    load_words,
    union_bbox,
    value_below,
    value_to_right,
)

# A standalone drawing number: numeric job, 3-digit run, 1-3 char suffix.
_DWGNO_RE = re.compile(r"^\d{3,}-\d{3}-?[A-Za-z][A-Za-z0-9]{0,2}$")
_SHT_OF_RE = re.compile(r"SHT\s+(\d+)\s+OF\s+(\d+)", re.I)
_PAGE_OF_RE = re.compile(r"Page\s+(\d+)\s+of\s+(\d+)", re.I)


def _extend_row_right(words: list[Word], row: list[Word],
                      max_gap: float = 12.0, row_tol: float = 3.0) -> list[Word]:
    """Continue a value row past its label's x-column while gaps stay small.

    ``value_below`` clips candidates to the label column, which truncates a
    value WIDER than its label: on 8601-011-CG the DISCRETE JOB NUMBERS list is
    six comma tokens and only the first three sit under the label. Measured on
    that sheet, list tokens are ~2 pt apart while the nearest unrelated
    title-block cell sits a 30-60 pt gutter away — a 12 pt cap extends the list
    without ever swallowing a neighbour.
    """
    if not row:
        return row
    out = list(row)
    rest = sorted(
        (w for w in words
         if abs(w.y0 - out[-1].y0) <= row_tol and w.x0 >= out[-1].x1),
        key=lambda w: w.x0,
    )
    for w in rest:
        if w.x0 - out[-1].x1 > max_gap:
            break
        out.append(w)
    return out


def _cell(words: list[Word], source: str = "native", confidence: float = 1.0) -> Cell | None:
    if not words:
        return None
    val = join(words)
    if not val:
        return None
    return Cell(value=val, bbox=union_bbox(words), confidence=confidence, source=source)


# --------------------------------------------------------------------------- #
# MAIN template
# --------------------------------------------------------------------------- #
def extract_main_titleblock(page, filename: str = "") -> dict[str, Cell]:
    words = load_words(page)
    lines = group_lines(words)
    tb: dict[str, Cell] = {}
    # The value cell (e.g. "CAPE ELECTRIC") and the dimension-notes cell to its
    # right are separated by a wide gutter (~43-63 pt on both A- and C-size
    # pages), while words *within* a value are near-touching (< 3 pt). A ~30 pt
    # gap cap stops the value from swallowing the notes cell.
    right_gap = 30.0

    def right(tokens, require_colon=False):
        # Try every matching label (bottom-most first: the title block is at the
        # bottom; stray drawing labels sit higher). Return the first with a value.
        hits = find_all_labels(lines, tokens, require_colon=require_colon)
        for line, lw in sorted(hits, key=lambda h: -h[0].y0):
            c = _cell(value_to_right(line, lw, max_gap=right_gap))
            if c:
                return c
        return None

    def below(tokens, require_colon=False, extend=False):
        hits = find_all_labels(lines, tokens, require_colon=require_colon)
        for line, lw in sorted(hits, key=lambda h: -h[0].y0):
            row = value_below(words, lw)
            if extend:
                row = _extend_row_right(words, row)
            c = _cell(row)
            if c:
                return c
        return None

    # CUST: and FOR: put their value to the right on the same line. Require the
    # colon so "CERTIFIED FOR CONSTRUCTION" can't masquerade as the FOR: field.
    if (c := right(["CUST"], require_colon=True)):
        tb["customer"] = c
    if (c := right(["FOR"], require_colon=True)):
        tb["project_name"] = c

    # These labels sit above their value.
    if (c := below(["CUSTOMER", "P.O.", "No."])):
        tb["customer_po"] = c
    if (c := below(["PROJECT", "NUMBER"], require_colon=True)):
        tb["job_number"] = c
    # DISCRETE JOB NUMBERS: a comma list of CAL tags wider than its own label
    # ("CAL8601N011CG, 021CG, ..."), so the row is extended past the label
    # column. Invisible to every rule until Sam's canary run (2026-08-19)
    # proved nothing ever read it.
    if (c := below(["DISCRETE", "JOB", "NUMBERS"], require_colon=True,
                   extend=True)):
        tb["discrete_jobs"] = c
    if (c := below(["SCALE"])):
        tb["scale"] = c
    if (c := below(["DWG", "SIZE"])):
        tb["dwg_size"] = c
    if (c := below(["ISS"])):
        tb["revision"] = c

    # Drawing number: standalone dwg-pattern token, bottom-most on the page
    # (top-of-sheet references share the pattern; the title-block one is lowest).
    dwg_candidates = [w for w in words if _DWGNO_RE.match(w.text)]
    if dwg_candidates:
        w = max(dwg_candidates, key=lambda w: w.y0)
        tb["drawing_number"] = Cell(value=w.text, bbox=w.bbox(), confidence=1.0)

    # sheet_of comes off the filename (e.g. "... SHT 1 OF 1").
    if (m := _SHT_OF_RE.search(filename)):
        tb["sheet_of"] = Cell(
            value=f"{m.group(1)} of {m.group(2)}", confidence=1.0, source="derived"
        )

    return tb


# --------------------------------------------------------------------------- #
# FAB template (QR-4.04.16)
# --------------------------------------------------------------------------- #
def extract_fab_titleblock(page, filename: str = "") -> dict[str, Cell]:
    words = load_words(page)
    lines = group_lines(words)
    tb: dict[str, Cell] = {}

    # "Job Number:8601" and "Drawing Number:A-8601-141" are glued tokens; the
    # value trails a colon. Match on the word carrying the colon.
    for w in words:
        t = w.text
        if t.upper().startswith("NUMBER:"):
            val = t.split(":", 1)[1].strip()
            if not val:
                continue
            # Distinguish job vs drawing number by the preceding label word.
            preceding = _word_left_of(words, w)
            key = None
            if preceding and preceding.text.upper().startswith("JOB"):
                key = "job_number"
            elif preceding and preceding.text.upper().startswith("DRAWING"):
                key = "drawing_number"
            elif val.isdigit():
                key = "job_number"
            else:
                key = "drawing_number"
            if key and key not in tb:
                tb[key] = Cell(value=val, bbox=w.bbox(), confidence=1.0)

    # Customer appears (last page) as "Customer: CAPE ELECTRIC".
    hit = find_label(lines, ["Customer"])
    if hit:
        line, lw = hit
        if (c := _cell(value_to_right(line, lw))):
            tb["customer"] = c

    # sheet_of: "Page X of 6" on the page; fall back to the filename.
    page_text = page.get_text()
    m = _PAGE_OF_RE.search(page_text) or _SHT_OF_RE.search(filename)
    if m:
        tb["sheet_of"] = Cell(
            value=f"{m.group(1)} of {m.group(2)}", confidence=1.0, source="derived"
        )

    return tb


def _word_left_of(words: list[Word], target: Word, max_gap: float = 30.0) -> Word | None:
    """The nearest word immediately to the left of ``target`` on the same line."""
    same_row = [
        w
        for w in words
        if w is not target
        and abs(w.cy - target.cy) <= 3
        and w.x1 <= target.x0 + 1
        and target.x0 - w.x1 <= max_gap
    ]
    if not same_row:
        return None
    return max(same_row, key=lambda w: w.x1)


def extract_titleblock(page, template: TemplateFamily, filename: str = "") -> dict[str, Cell]:
    """Dispatch to the right template extractor."""
    if template is TemplateFamily.MAIN:
        return extract_main_titleblock(page, filename)
    if template is TemplateFamily.FAB:
        return extract_fab_titleblock(page, filename)
    return {}
