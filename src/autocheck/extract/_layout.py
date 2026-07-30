"""Shared word/line geometry helpers for the native-text extractors.

PyMuPDF's ``page.get_text("words")`` yields tuples
``(x0, y0, x1, y1, word, block_no, line_no, word_no)``. Everything the title
block and BOM extractors need is built on top of that: grouping words into
visual lines, locating a label by text, and reading the value cell adjacent to a
label (to the right on the same line, or on the line directly below). Locating by
label — never by absolute coordinate — is what lets the same code handle the
A-size, C-size and portrait pages.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import BBox


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    def bbox(self) -> BBox:
        return BBox(x0=self.x0, y0=self.y0, x1=self.x1, y1=self.y1)


@dataclass
class Line:
    words: list[Word]
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


def load_words(page) -> list[Word]:
    out = []
    for w in page.get_text("words"):
        out.append(Word(w[0], w[1], w[2], w[3], w[4]))
    return out


def group_lines(words: list[Word], y_tol: float = 3.0) -> list[Line]:
    """Cluster words into visual lines by vertical proximity of their centers."""
    ws = sorted(words, key=lambda w: (round(w.cy, 1), w.x0))
    lines: list[Line] = []
    cur: list[Word] = []
    cur_cy: float | None = None
    for w in ws:
        if cur_cy is None or abs(w.cy - cur_cy) <= y_tol:
            cur.append(w)
            cur_cy = w.cy if cur_cy is None else (cur_cy + w.cy) / 2
        else:
            lines.append(_finish_line(cur))
            cur = [w]
            cur_cy = w.cy
    if cur:
        lines.append(_finish_line(cur))
    return lines


def _finish_line(words: list[Word]) -> Line:
    ws = sorted(words, key=lambda w: w.x0)
    return Line(
        words=ws,
        text=" ".join(w.text for w in ws),
        x0=min(w.x0 for w in ws),
        y0=min(w.y0 for w in ws),
        x1=max(w.x1 for w in ws),
        y1=max(w.y1 for w in ws),
    )


def union_bbox(words: list[Word]) -> BBox | None:
    if not words:
        return None
    return BBox(
        x0=min(w.x0 for w in words),
        y0=min(w.y0 for w in words),
        x1=max(w.x1 for w in words),
        y1=max(w.y1 for w in words),
    )


def find_all_labels(
    lines: list[Line], tokens: list[str], require_colon: bool = False
) -> list[tuple[Line, list[Word]]]:
    """All lines containing ``tokens`` as consecutive words (case-insensitive,
    tolerant of trailing ``:``/``.``). Ordered as the lines are (top -> bottom).

    ``require_colon`` demands the label's last word actually end in ':' — this
    distinguishes a real title-block field (``FOR:``) from the same token used in
    prose (``CERTIFIED FOR CONSTRUCTION``)."""
    want = [t.upper().rstrip(":.") for t in tokens]
    hits: list[tuple[Line, list[Word]]] = []
    for line in lines:
        ws = line.words
        for i in range(len(ws) - len(want) + 1):
            if all(ws[i + j].text.upper().rstrip(":.") == want[j] for j in range(len(want))):
                if require_colon and not ws[i + len(want) - 1].text.rstrip().endswith(":"):
                    continue
                hits.append((line, ws[i : i + len(want)]))
                break
    return hits


def find_label(lines: list[Line], tokens: list[str]) -> tuple[Line, list[Word]] | None:
    """First line containing ``tokens`` as consecutive words, else ``None``."""
    hits = find_all_labels(lines, tokens)
    return hits[0] if hits else None


def value_to_right(
    line: Line, label_words: list[Word], max_gap: float = 80.0
) -> list[Word]:
    """Words on the same line to the right of the label, up to the first big gap."""
    label_x1 = max(w.x1 for w in label_words)
    label_set = {id(w) for w in label_words}
    right = [w for w in line.words if id(w) not in label_set and w.x0 >= label_x1 - 1]
    right.sort(key=lambda w: w.x0)
    out: list[Word] = []
    prev_x1 = label_x1
    for w in right:
        if w.x0 - prev_x1 > max_gap:
            break
        out.append(w)
        prev_x1 = w.x1
    return out


def value_below(
    words: list[Word],
    label_words: list[Word],
    max_dy: float = 22.0,
    x_pad: float = 8.0,
    row_tol: float = 3.0,
) -> list[Word]:
    """Words directly below the label, within its x-column, on the nearest row.

    Operates on raw words (not grouped lines) so a tall neighbouring glyph — e.g.
    the 12 pt drawing number that vertically overlaps the SCALE row — cannot pull
    an unrelated value into the same "line".
    """
    lx0 = min(w.x0 for w in label_words) - x_pad
    lx1 = max(w.x1 for w in label_words) + x_pad
    label_y1 = max(w.y1 for w in label_words)
    cand = [
        w
        for w in words
        if lx0 <= w.cx <= lx1 and w.y0 >= label_y1 - 1 and (w.y0 - label_y1) <= max_dy
    ]
    if not cand:
        return []
    top_y = min(w.y0 for w in cand)
    row = [w for w in cand if abs(w.y0 - top_y) <= row_tol]
    row.sort(key=lambda w: w.x0)
    return row


def join(words: list[Word]) -> str:
    return " ".join(w.text for w in words).strip()
