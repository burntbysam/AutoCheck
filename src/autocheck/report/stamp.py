"""The QC stamp: geometry + empty-area placement + post-stamp verification.

Geometry is measured from the reference stamped PDFs in
``corpus/reference_markups/`` and locked in CLAUDE.md > "Stamp geometry". The
reference wins over any hardcoded value; the constants below were re-measured
against ``8601-131-A5 ... checked by SS.pdf`` (clean) and
``8601-205-I ... COMMENTS by SS.pdf`` (flagged, B=3) and match exactly.

Placement is NOT a hardcoded corner. Page 1 is rendered to grayscale at 72 dpi
(1 px = 1 pt); an integral image of dark pixels drives a sliding-window search
for empty space, tried in candidate order TL -> TR -> BL -> BR -> MID with a
progressively relaxed emptiness test. The chosen footprint is then re-rendered
from the (pre-stamp) page and verified to contain zero dark pixels.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

import fitz  # PyMuPDF
import numpy as np

# --------------------------------------------------------------------------- #
# Geometry constants (measured; reference wins)
# --------------------------------------------------------------------------- #
RED = (1.0, 0.0, 0.0)
FONT = "helv"          # Helvetica regular
FONT_SIZE = 12.0
BOX_STROKE = 0.5

BOX1_W = 107.2
BOX1_H = 48.1
BOX2_W = 38.2
BOX2_H = 61.9
BOX2_DX = 107.4        # Box2 left relative to Box1 left
BOX2_DY = -7.6         # Box2 top relative to Box1 top (extends above Box1)

TEXT_INSET = 4.3       # from a box's left edge
FIRST_BASELINE = 14.8  # from a box's top edge
LINE_SPACING = 13.8

# Combined footprint: left = Box1 left, top = Box2 top.
FOOT_W = 145.6         # 107.2 + 38.2 + (107.4 - 107.2 gap)  -> measured 145.6
FOOT_H = 61.9          # = Box2 height (the taller box)

# --------------------------------------------------------------------------- #
# Placement search parameters
# --------------------------------------------------------------------------- #
PAD = 10               # clear margin required around the footprint
EDGE_MARGIN = 15       # preferred clearance from the page edges
EDGE_MARGIN_MIN = 8    # hard floor: below this a printer may clip the stamp.
                       # Between the two, a clear spot near the edge always beats
                       # a stamp printed over the drawing.
STEP = 6               # window slide step, px (= pt at 72 dpi)
VERIFY_SCALE = 3.0     # dpi multiplier for the collision verify (216 dpi)

# Emptiness tests, strict -> relaxed: (max dark px in window, min mean gray).
_THRESHOLDS = [
    (0, 253.0),
    (3, 251.0),
    (10, 249.0),
    (30, 245.0),
]

_CANDIDATE_ORDER = ("TL", "TR", "BL", "BR", "MID")


@dataclass
class StampPlacement:
    """Where the stamp landed and how sure we are it is clear."""

    footprint: tuple[float, float, float, float]  # (x0, y0, x1, y1) in pt
    box1: tuple[float, float, float, float]
    box2: tuple[float, float, float, float]
    threshold_level: int          # index into _THRESHOLDS, or -1 for fallback
    window_dark: int              # dark px in the chosen (padded) window
    verify_residual: int          # dark px under the footprint at verify dpi
    fallback: bool = False        # True if no empty window was found
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Integral-image helpers
# --------------------------------------------------------------------------- #
def _integral(a: np.ndarray) -> np.ndarray:
    """Summed-area table with a zero row/col padded at top/left.

    Uses signed int64 so the four-term rect-sum subtraction never underflows
    (unsigned integrals wrap on the intermediate subtraction and corrupt the
    count).
    """
    return np.pad(a.astype(np.int64).cumsum(0).cumsum(1), ((1, 0), (1, 0)))


def _rect_sum(I: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> float:
    """Sum over [y0:y1, x0:x1) using a padded integral image ``I``."""
    return float(I[y1, x1] - I[y0, x1] - I[y1, x0] + I[y0, x0])


# --------------------------------------------------------------------------- #
# Candidate window positions per quadrant
# --------------------------------------------------------------------------- #
def _candidate_positions(cand, xs, ys, win_w, win_h, mx, my):
    pts = []
    for y in ys:
        for x in xs:
            cx = x + win_w / 2.0
            cy = y + win_h / 2.0
            in_left = cx <= mx
            in_top = cy <= my
            if cand == "TL" and in_left and in_top:
                pts.append((x, y))
            elif cand == "TR" and (not in_left) and in_top:
                pts.append((x, y))
            elif cand == "BL" and in_left and (not in_top):
                pts.append((x, y))
            elif cand == "BR" and (not in_left) and (not in_top):
                pts.append((x, y))
            elif cand == "MID":
                pts.append((x, y))
    if cand == "TL":
        pts.sort(key=lambda p: (p[1], p[0]))
    elif cand == "TR":
        pts.sort(key=lambda p: (p[1], -p[0]))
    elif cand == "BL":
        pts.sort(key=lambda p: (-p[1], p[0]))
    elif cand == "BR":
        pts.sort(key=lambda p: (-p[1], -p[0]))
    else:  # MID
        pts.sort(key=lambda p: (p[0] + win_w / 2.0 - mx) ** 2
                 + (p[1] + win_h / 2.0 - my) ** 2)
    return pts


# --------------------------------------------------------------------------- #
# Post-stamp verification (footprint must be truly empty)
# --------------------------------------------------------------------------- #
def _footprint_dark(page: "fitz.Page", fx: float, fy: float,
                    dpi_scale: float = VERIFY_SCALE) -> int:
    """Re-render just the footprint clip and count dark (gray<200) pixels."""
    rect = fitz.Rect(fx, fy, fx + FOOT_W, fy + FOOT_H)
    pix = page.get_pixmap(matrix=fitz.Matrix(dpi_scale, dpi_scale),
                          clip=rect, colorspace=fitz.csGRAY, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    return int((arr < 200).sum())


# --------------------------------------------------------------------------- #
# Placement search
# --------------------------------------------------------------------------- #
def find_placement(page: "fitz.Page") -> StampPlacement:
    """Locate an empty footprint for the stamp on ``page``.

    Renders the page as-is (so any finding annotations already drawn are
    avoided too). Three passes, strictest-first:

      A. Spec 72-dpi search of the PADDED window (footprint + PAD clearance),
         candidate order TL->TR->BL->BR->MID, progressively relaxed emptiness;
         a match is accepted only if the high-res footprint verify is 0 dark.
         This prefers spots with full clearance around the stamp.
      B. If no padded window verifies clean (dense drawing where every padded
         window clips nearby linework), a high-res whole-page search for a
         FOOTPRINT-sized pocket with zero dark pixels, candidate-ordered. This
         guarantees a genuinely collision-free placement whenever one exists,
         honoring the non-negotiable "place only where it fits".
      C. Ultimate fallback: the least-collision footprint seen, with its
         non-zero residual reported honestly.
    """
    pix = page.get_pixmap(matrix=fitz.Matrix(1, 1),
                          colorspace=fitz.csGRAY, alpha=False)
    arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    H, W = arr.shape

    I_dark = _integral(arr < 200)
    I_gray = _integral(arr.astype(np.int64))

    win_w = int(round(FOOT_W + 2 * PAD))
    win_h = int(round(FOOT_H + 2 * PAD))
    area = float(win_w * win_h)
    mx, my = W / 2.0, H / 2.0

    # High-res dark map for exact footprint collision counts (used by B and the
    # least-collision fallback). Built once and reused.
    hpix = page.get_pixmap(matrix=fitz.Matrix(VERIFY_SCALE, VERIFY_SCALE),
                           colorspace=fitz.csGRAY, alpha=False)
    harr = np.frombuffer(hpix.samples, dtype=np.uint8).reshape(hpix.height, hpix.width)
    HI = _integral(harr < 200)

    def hi_footprint_dark(fx, fy):
        px0 = int(round(fx * VERIFY_SCALE)); py0 = int(round(fy * VERIFY_SCALE))
        px1 = int(round((fx + FOOT_W) * VERIFY_SCALE))
        py1 = int(round((fy + FOOT_H) * VERIFY_SCALE))
        px1 = min(px1, HI.shape[1] - 1); py1 = min(py1, HI.shape[0] - 1)
        return int(_rect_sum(HI, px0, py0, px1, py1))

    max_x = W - EDGE_MARGIN - win_w
    max_y = H - EDGE_MARGIN - win_h
    if max_x < EDGE_MARGIN or max_y < EDGE_MARGIN:
        fx = float(EDGE_MARGIN + PAD)
        fy = float(EDGE_MARGIN + PAD)
        resid = _footprint_dark(page, fx, fy)
        return _build_placement(fx, fy, -1, 0, resid, fallback=True,
                                notes=["page smaller than stamp window; clamped"])

    xs = list(range(EDGE_MARGIN, max_x + 1, STEP))
    ys = list(range(EDGE_MARGIN, max_y + 1, STEP))

    # --- Pass A: padded-window search at 72 dpi, verify footprint at high res.
    cand_pts = {c: _candidate_positions(c, xs, ys, win_w, win_h, mx, my)
                for c in _CANDIDATE_ORDER}
    best = None  # (residual, fx, fy) least-collision seen
    for level, (dmax, gmin) in enumerate(_THRESHOLDS):
        for cand in _CANDIDATE_ORDER:
            for (x, y) in cand_pts[cand]:
                dc = _rect_sum(I_dark, x, y, x + win_w, y + win_h)
                mean = _rect_sum(I_gray, x, y, x + win_w, y + win_h) / area
                if dc <= dmax and mean >= gmin:
                    fx = float(x + PAD)
                    fy = float(y + PAD)
                    resid = _footprint_dark(page, fx, fy)
                    if resid == 0:
                        return _build_placement(fx, fy, level, int(dc), resid)
                    if best is None or resid < best[0]:
                        best = (resid, fx, fy)

    # --- Pass B: high-res footprint-direct search for a zero-collision pocket.
    fmax_x = W - EDGE_MARGIN - int(round(FOOT_W))
    fmax_y = H - EDGE_MARGIN - int(round(FOOT_H))
    fxs = list(range(EDGE_MARGIN, max(EDGE_MARGIN, fmax_x) + 1, STEP))
    fys = list(range(EDGE_MARGIN, max(EDGE_MARGIN, fmax_y) + 1, STEP))
    fcand = {c: _candidate_positions(c, fxs, fys, int(round(FOOT_W)),
                                     int(round(FOOT_H)), mx, my)
             for c in _CANDIDATE_ORDER}
    for cand in _CANDIDATE_ORDER:
        for (x, y) in fcand[cand]:
            resid = hi_footprint_dark(float(x), float(y))
            if resid == 0:
                # Confirm with an independent clip re-render (spec: re-render
                # the chosen footprint from the original page).
                confirm = _footprint_dark(page, float(x), float(y))
                if confirm == 0:
                    return _build_placement(
                        float(x), float(y), -2, 0, confirm,
                        notes=["footprint-direct placement (no full padded "
                               "clearance available on this dense sheet)"])
            if best is None or resid < best[0]:
                best = (resid, float(x), float(y))

    # --- Pass B2: same search with the edge margin relaxed to its floor.
    #
    # EDGE_MARGIN is OUR preference; "place only where it fits without colliding
    # with existing text or geometry" is Sam's non-negotiable. When the two
    # conflict, the preference has to give way. Measured on 8601-141F: the page
    # has 3410 collision-free footprints, and the roomiest sits 13pt from the
    # edge — two points inside the 15pt margin. The old code rejected every one
    # of them and stamped through "*CAL8601N141*" instead. Missing a clean spot
    # by 2pt and printing over the drawing is the wrong trade.
    if EDGE_MARGIN_MIN < EDGE_MARGIN:
        bmax_x = W - EDGE_MARGIN_MIN - int(round(FOOT_W))
        bmax_y = H - EDGE_MARGIN_MIN - int(round(FOOT_H))
        bxs = list(range(EDGE_MARGIN_MIN, max(EDGE_MARGIN_MIN, bmax_x) + 1, STEP))
        bys = list(range(EDGE_MARGIN_MIN, max(EDGE_MARGIN_MIN, bmax_y) + 1, STEP))
        bcand = {c: _candidate_positions(c, bxs, bys, int(round(FOOT_W)),
                                         int(round(FOOT_H)), mx, my)
                 for c in _CANDIDATE_ORDER}
        for cand in _CANDIDATE_ORDER:
            for (x, y) in bcand[cand]:
                if hi_footprint_dark(float(x), float(y)) != 0:
                    continue
                confirm = _footprint_dark(page, float(x), float(y))
                if confirm == 0:
                    return _build_placement(
                        float(x), float(y), -3, 0, confirm,
                        notes=["footprint-direct placement near the page edge "
                               "(no clear spot inside the preferred margin)"])

    # --- Pass C: least-collision fallback, residual reported.
    resid, fx, fy = best
    final_resid = _footprint_dark(page, fx, fy)
    return _build_placement(
        fx, fy, -1, -1, final_resid, fallback=True,
        notes=[f"no collision-free spot found; using least-collision footprint "
               f"(residual={final_resid} dark px). MANUAL REVIEW of stamp "
               f"placement advised."],
    )


def _build_placement(fx, fy, level, window_dark, resid, fallback=False, notes=None):
    box1 = (fx, fy - BOX2_DY, fx + BOX1_W, fy - BOX2_DY + BOX1_H)
    box2 = (fx + BOX2_DX, fy, fx + BOX2_DX + BOX2_W, fy + BOX2_H)
    foot = (fx, fy, fx + FOOT_W, fy + FOOT_H)
    return StampPlacement(
        footprint=foot, box1=box1, box2=box2,
        threshold_level=level, window_dark=window_dark,
        verify_residual=resid, fallback=fallback, notes=notes or [],
    )


# --------------------------------------------------------------------------- #
# Drawing
# --------------------------------------------------------------------------- #
def place_stamp(page: "fitz.Page", initials: str, is_clean: bool,
                b_count: int, status_text: str | None = None) -> StampPlacement:
    """Find an empty spot and draw the QC stamp on ``page``.

    ``status_text`` defaults to "No Issues" (clean) or "See highlights"
    (flagged/needs-review). ``b_count`` is drawn in Box2 (0 when clean).
    Returns the :class:`StampPlacement` (coords + verification residual).
    """
    if status_text is None:
        status_text = "No Issues" if is_clean else "See highlights"
    b = 0 if is_clean else int(b_count)
    date_str = datetime.date.today().strftime("%m/%d/%Y")

    placement = find_placement(page)
    fx, fy = placement.footprint[0], placement.footprint[1]

    # Boxes: Box1 (approval) sits 7.6 below the footprint top; Box2 (counts) at top.
    box1 = fitz.Rect(*placement.box1)
    box2 = fitz.Rect(*placement.box2)
    page.draw_rect(box1, color=RED, width=BOX_STROKE, fill=None)
    page.draw_rect(box2, color=RED, width=BOX_STROKE, fill=None)

    # Box1 text: baseline at Box1 top + 14.8, spacing 13.8.
    box1_top = fy - BOX2_DY
    lines1 = [f"Checked By: {initials}", f"Date: {date_str}", status_text]
    for i, line in enumerate(lines1):
        page.insert_text(
            (fx + TEXT_INSET, box1_top + FIRST_BASELINE + i * LINE_SPACING),
            line, fontname=FONT, fontsize=FONT_SIZE, color=RED,
        )

    # Box2 text: B / V / G / E.
    x2 = fx + BOX2_DX + TEXT_INSET
    lines2 = [f"B = {b}", "V = 0", "G = 0", "E = 0"]
    for i, line in enumerate(lines2):
        page.insert_text(
            (x2, fy + FIRST_BASELINE + i * LINE_SPACING),
            line, fontname=FONT, fontsize=FONT_SIZE, color=RED,
        )

    return placement
