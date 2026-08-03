"""Condition primitives — the vocabulary rule YAML composes from.

Each primitive is a named check. A rule YAML sets ``check: <name>`` plus ``params``
and a ``message`` template; the engine calls the matching function here. Adding a
genuinely new kind of check means adding a primitive here (coordinate with the
engine owner) — rule authors do NOT write Python.

Signature (all primitives):
    fn(sheet, ctx, params, doc) -> PrimitiveResult

``PrimitiveResult`` carries the emitted findings and ``raw_matches`` (the count
before suppression) so the engine can assert the reconciliation invariant
``raw == surviving + suppressed`` per page. Non-scanning checks set raw_matches to
the number of findings they emit (reconciliation then holds trivially).

Findings are always FAIL or NEEDS_REVIEW. A primitive that finds nothing wrong
returns no findings and the engine records a PASS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..models import (
    BBox,
    Cell,
    Finding,
    Region,
    RuleClass,
    Severity,
    Status,
    IssueCategory,
)

# Default template placeholders that mean "not filled in". Case-insensitive.
DEFAULT_PLACEHOLDERS = ["XXXX", "XXX", "XX", "TBD", "TBA", "????", "???", "??", "N/A", "TBA", "PLACEHOLDER"]


@dataclass
class PrimitiveResult:
    findings: list[Finding] = field(default_factory=list)
    raw_matches: int = 0


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
def _region(name: str | None) -> Region:
    if not name:
        return Region.UNKNOWN
    try:
        return Region(name)
    except ValueError:
        return Region.UNKNOWN


def _mk(
    rule_id: str,
    params: dict,
    *,
    status: Status,
    page_no: int,
    sheet_type: str,
    region: Region,
    message: str,
    bbox: BBox | None = None,
    expected: str | None = None,
    found: str | None = None,
    confidence: float = 1.0,
) -> Finding:
    return Finding(
        rule_id=rule_id,
        title=params.get("title", rule_id),
        severity=Severity(params.get("severity", "error")),
        rule_class=RuleClass(params.get("rule_class", "intrinsic")),
        category=IssueCategory(params.get("category", "B")),
        status=status,
        page_no=page_no,
        region=region,
        sheet_type=sheet_type,
        bbox=bbox,
        message=message,
        expected=expected,
        found=found,
        confidence=confidence,
    )


def _fmt(template: str, **kw) -> str:
    try:
        return template.format(**kw)
    except (KeyError, IndexError):
        return template


def iter_text_cells(sheet):
    """Yield (region, key, Cell) over every readable value on the sheet:
    title-block fields, BOM cells, and raw text spans. Used by scanning checks."""
    for key, cell in sheet.title_block.items():
        if cell and cell.value:
            yield Region.TITLE_BLOCK, key, cell
    for i, row in enumerate(sheet.bom_rows):
        for col, cell in row.cells.items():
            if cell and cell.value:
                yield Region.BOM, f"row{row.row_no or i}.{col}", cell
    for span in sheet.text_spans:
        if span.text:
            yield Region.UNKNOWN, "span", Cell(
                value=span.text, bbox=span.bbox, confidence=span.confidence, source=span.source
            )


# --------------------------------------------------------------------------- #
# Primitive: field_populated
# --------------------------------------------------------------------------- #
def field_populated(sheet, ctx, params, doc) -> PrimitiveResult:
    """A required title-block field must be non-blank and not a placeholder.

    params: field, region(=title_block), allow_values([]), placeholders(defaults),
            message, missing_message.
    """
    field_name = params["field"]
    region = _region(params.get("region", "title_block"))
    allow = {v.upper() for v in params.get("allow_values", [])}
    placeholders = {p.upper() for p in params.get("placeholders", DEFAULT_PLACEHOLDERS)}
    cell = sheet.title_block.get(field_name)

    if cell is None:
        msg = _fmt(params.get("missing_message", params["message"]), field=field_name, found="(not located)")
        return PrimitiveResult(
            [_mk(params["_rule_id"], params, status=Status.NEEDS_REVIEW, page_no=sheet.page_no,
                 sheet_type=sheet.sheet_type, region=region, message=msg, found=None,
                 confidence=0.4)],
            raw_matches=1,
        )

    val = (cell.value or "").strip()
    up = val.upper()
    if up in allow:
        return PrimitiveResult([], 0)
    if val == "" or up in placeholders:
        found = val if val else "(blank)"
        msg = _fmt(params["message"], field=field_name, found=found)
        return PrimitiveResult(
            [_mk(params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
                 sheet_type=sheet.sheet_type, region=region, message=msg, bbox=cell.bbox,
                 found=found, confidence=cell.confidence)],
            raw_matches=1,
        )
    return PrimitiveResult([], 0)


# --------------------------------------------------------------------------- #
# Primitive: field_matches_regex
# --------------------------------------------------------------------------- #
def field_matches_regex(sheet, ctx, params, doc) -> PrimitiveResult:
    """A field's value must match a regex (literal or drawn from JobContext).

    params: field, pattern | pattern_context, region, message.
    """
    field_name = params["field"]
    region = _region(params.get("region", "title_block"))
    pattern = params.get("pattern")
    if pattern is None and params.get("pattern_context"):
        pattern = getattr(ctx, params["pattern_context"], None)
    if pattern is None and params.get("derive_from_job") and ctx.job_number:
        from ..reference.context import default_drawing_number_pattern
        pattern = default_drawing_number_pattern(ctx.job_number)

    if pattern is None:
        return PrimitiveResult(
            [_mk(params["_rule_id"], params, status=Status.NEEDS_REVIEW, page_no=sheet.page_no,
                 sheet_type=sheet.sheet_type, region=region,
                 message=_fmt("Cannot check {field} — no pattern available in the job context.",
                              field=field_name), confidence=0.4)],
            raw_matches=1,
        )

    cell = sheet.title_block.get(field_name)
    if cell is None or not (cell.value or "").strip():
        return PrimitiveResult(
            [_mk(params["_rule_id"], params, status=Status.NEEDS_REVIEW, page_no=sheet.page_no,
                 sheet_type=sheet.sheet_type, region=region,
                 message=_fmt(params.get("missing_message",
                              "Could not read {field} to check its format."), field=field_name),
                 confidence=0.4)],
            raw_matches=1,
        )

    val = cell.value.strip()
    if re.match(pattern, val):
        return PrimitiveResult([], 0)
    msg = _fmt(params["message"], field=field_name, found=val, expected=pattern)
    return PrimitiveResult(
        [_mk(params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
             sheet_type=sheet.sheet_type, region=region, message=msg, bbox=cell.bbox,
             found=val, expected=params.get("expected_label", pattern), confidence=cell.confidence)],
        raw_matches=1,
    )


# --------------------------------------------------------------------------- #
# Primitive: bom_item_sequence
# --------------------------------------------------------------------------- #
def bom_item_sequence(sheet, ctx, params, doc) -> PrimitiveResult:
    """BOM item numbers on populated rows must be sequential from 1 and unique.

    A 'populated' row has content beyond the item number (description or part_no).
    params: message_gap, message_dup, message_order.
    """
    rows = []
    for i, row in enumerate(sheet.bom_rows):
        cells = row.cells
        # A real BOM item has a PART NUMBER. Note/continuation lines that leak into
        # the description column (e.g. "QUANTITIES SHOWN FOR (1) ASSEMBLY") and empty
        # pre-numbered template rows have no part_no and must not count as items.
        part = cells.get("part_no")
        has_part = bool(part and (part.value or "").strip())
        if row.row_no is not None and has_part:
            rows.append(row)

    if not rows:
        # Nothing to check with confidence; let the engine's extraction gate decide.
        return PrimitiveResult([], 0)

    # Row order from y-clustering can be jumbled (multi-column blank regions), so
    # sequence is judged on the row_no values, not on emission order.
    rows.sort(key=lambda r: r.row_no)

    findings: list[Finding] = []
    seen: dict[int, int] = {}
    nums = [r.row_no for r in rows]

    # Duplicates
    for r in rows:
        n = r.row_no
        seen[n] = seen.get(n, 0) + 1
    for r in rows:
        if seen[r.row_no] > 1:
            findings.append(_mk(
                params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
                sheet_type=sheet.sheet_type, region=Region.BOM,
                message=_fmt(params.get("message_dup", params["message"]), found=str(r.row_no)),
                bbox=r.bbox, found=str(r.row_no)))
            seen[r.row_no] = 0  # report each dup value once

    # Gaps / non-sequential (expected 1..max with no gaps)
    unique_sorted = sorted(set(nums))
    expected = list(range(1, (unique_sorted[-1] if unique_sorted else 0) + 1))
    missing = sorted(set(expected) - set(unique_sorted))
    if missing:
        findings.append(_mk(
            params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
            sheet_type=sheet.sheet_type, region=Region.BOM,
            message=_fmt(params.get("message_gap", params["message"]),
                         found=", ".join(map(str, missing))),
            bbox=rows[0].bbox, found=", ".join(map(str, missing)),
            expected="1.." + str(unique_sorted[-1])))

    return PrimitiveResult(findings, raw_matches=len(findings))


# --------------------------------------------------------------------------- #
# Primitive: sheet_count_consistency
# --------------------------------------------------------------------------- #
_SHEET_OF = re.compile(r"SHEET\s+(\d+)\s+OF\s+(\d+)", re.I)
_PAGE_OF = re.compile(r"PAGE\s+(\d+)\s+OF\s+(\d+)", re.I)


def sheet_count_consistency(sheet, ctx, params, doc) -> PrimitiveResult:
    """'SHEET x OF y' (or 'PAGE x OF y') must agree with the document page count.

    Absence is not a failure (not every sheet carries the callout). params:
    message. ``doc`` provides ``page_count``.
    """
    text = " ".join(s.text for s in sheet.text_spans)
    cell = sheet.title_block.get("sheet_of")
    if cell and cell.value:
        text = cell.value + " " + text
    m = _SHEET_OF.search(text) or _PAGE_OF.search(text)
    if not m:
        return PrimitiveResult([], 0)

    x, y = int(m.group(1)), int(m.group(2))
    page_count = getattr(doc, "page_count", None)
    findings = []
    if page_count is not None and y != page_count:
        findings.append(_mk(
            params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
            sheet_type=sheet.sheet_type, region=Region.TITLE_BLOCK,
            message=_fmt(params["message"], found=f"OF {y}", expected=f"OF {page_count}"),
            bbox=cell.bbox if cell else None, found=str(y), expected=str(page_count)))
    return PrimitiveResult(findings, raw_matches=len(findings))


# --------------------------------------------------------------------------- #
# Primitive: contamination_scan  (ported v1.3 contamination, whitelist model)
# --------------------------------------------------------------------------- #
# A job-shaped token: a 4-digit job code that is a drawing-number prefix
# (followed by an optional separator and a 3-digit run) OR a concatenated part
# form. This targets job codes without flagging dimensions/years, because a bare
# 4-digit number NOT followed by a 3-digit run does not match.
_JOB_IN_CONTEXT = re.compile(r"(?<!\d)(\d{4})[-\s]?(\d{3})(?!\d)")

# --------------------------------------------------------------------------- #
# Identity tokens on a sheet whose title block cannot be read
# --------------------------------------------------------------------------- #
# On a vector-only sheet the title block does not exist as text, so OCR'd page
# text is the ONLY place the job number appears. Three shapes carry a job code on
# these drawings, measured across the real 8601 job:
#
#   8600-205-I          drawing number      -> code followed by a 3-digit run
#   CAL8600N001CG       nVent tag           -> code inside a CAL...N tag
#   8600                bare code
#
# The first two are unambiguous job positions. A bare 4-digit number is not - the
# same shape matches alloy 3003 and the year 2026 - so a bare token counts only
# when it is in the job's own numeric family (same leading digit as this job's
# number). Measured on the three vector sheets available: 3/3 real errors on
# 205-I, 0 false positives on 201-I and 203-I.
_IDENT_DRAWING_NO = re.compile(r"(?<!\d)(\d{4})(?=-\d{3})")
_IDENT_CAL_TAG = re.compile(r"CAL(\d{4})(?=[A-Za-z])", re.I)
_DATE_LIKE = re.compile(r"\d{1,2}/\d{1,2}/\d{2,4}")


def identity_tokens(text: str, job: str):
    """Yield (kind, code, offset) for job-shaped codes in ``text``.

    ``job`` supplies the numeric family for the bare-token case. Date-looking
    text is skipped outright: AutoCheck's own stamp prints ``07/20/2026`` on
    every sheet it has already touched, and 2026 is otherwise a fine 4-digit
    token.
    """
    if not text or _DATE_LIKE.search(text):
        return
    hits: list[tuple[str, str, int]] = []
    for m in _IDENT_DRAWING_NO.finditer(text):
        hits.append(("drawing number", m.group(1), m.start(1)))
    for m in _IDENT_CAL_TAG.finditer(text):
        hits.append(("tag", m.group(1), m.start(1)))
    if job and job[0].isdigit():
        family = re.compile(rf"(?<!\d){re.escape(job[0])}\d{{{len(job) - 1}}}(?!\d)")
        for m in family.finditer(text):
            # Don't re-report a code already captured in a stronger context.
            if not any(abs(m.start() - h[2]) <= 4 for h in hits):
                hits.append(("job number", m.group(0), m.start()))
    yield from hits


def fab_item_numbers_unique(sheet, ctx, params, doc) -> PrimitiveResult:
    """FAB item numbers ("A.0100", "CF.12") must not repeat on a sheet.

    DUPLICATES ONLY, deliberately. The obvious companion check - "no gaps in the
    sequence" - is NOT done here, because the real data says it would be wrong:
    on 8601-141F, which Sam confirms is clean, group CF skips 8 and 11, CG skips
    8/17/18, EA2 skips 2 and 11 and LS skips 9 and 10. Gaps are ordinary in FAB
    numbering (items get dropped during design), so flagging them would
    manufacture false accusations on a good drawing - exactly the failure this
    release is fixing on the MAIN template.

    A repeated item number, by contrast, is unambiguous: two rows cannot both be
    A.0104.

    params: message, message_dup. Reconciliation: raw == emitted.
    """
    key = params.get("cell", "item_no")
    seen: dict[str, list] = {}
    for row in sheet.bom_rows:
        cell = row.cells.get(key)
        val = (cell.value or "").strip() if cell else ""
        if not val or "." not in val:
            # Bare assembly headers ("A", "JB2") legitimately repeat as group
            # titles; only numbered sub-items are required to be unique.
            continue
        seen.setdefault(val, []).append(row)

    findings: list[Finding] = []
    for val, rows in seen.items():
        if len(rows) < 2:
            continue
        for row in rows[1:]:
            findings.append(_mk(
                params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
                sheet_type=sheet.sheet_type, region=Region.BOM,
                message=_fmt(params.get("message_dup", params["message"]), found=val),
                bbox=row.bbox, found=val))
    return PrimitiveResult(findings, raw_matches=len(findings))


def contamination_scan(sheet, ctx, params, doc) -> PrimitiveResult:
    """Flag a foreign job on the drawing, whitelist model.

    Identity is read from the title block WHEN THAT IS POSSIBLE: the drawing's own
    fields (PROJECT NUMBER, drawing number prefix) must carry this job's number.
    A broad body scan is deliberately NOT done on such a sheet, because it
    re-flags legitimate cross-job part references (e.g. 8576-302-I on 141F) that
    the now-scrapped 300-series suppression rule used to allow.

    **When the title block cannot be read at all, the page text is the only
    identity we have, so it is scanned** (``scan_identity_when_unreadable``,
    default on). This is not a relaxation of the false-positive rule, it is the
    same rule applied to the only available source: without it a vector-only
    sheet gets NO content check whatsoever, which is how ``8601-205-I`` — the one
    corpus drawing with known errors — reported zero of its three for the whole
    of v1.0. Such a sheet is NEEDS_REVIEW regardless, so a human is already
    looking; missing all three real errors costs far more than an extra box.

    Required context: job_number -> else NEEDS_REVIEW (never PASS).
    params: message, message_field, message_token, identity_fields, scan_body,
            job_family, scan_identity_when_unreadable.
    Reconciliation: raw_matches == emitted (suppression empty in v1.0).
    """
    job = ctx.job_number
    if not job:
        return PrimitiveResult(
            [_mk(params["_rule_id"], params, status=Status.NEEDS_REVIEW, page_no=sheet.page_no,
                 sheet_type=sheet.sheet_type, region=Region.UNKNOWN,
                 message="Cannot check for foreign job numbers — no job number in the job context.",
                 confidence=0.4)],
            raw_matches=1,
        )

    findings: list[Finding] = []
    seen: set[tuple] = set()

    def _pos(cell) -> tuple:
        # Rounded to a 4pt grid, not to the point: the same token read by two OCR
        # passes lands a point apart, and one wrong job number must count once.
        if not cell.bbox:
            return (0, 0)
        return (round(cell.bbox.x0 / 4), round(cell.bbox.y0 / 4))

    def _emit(code, cell, region, msg_template, **fmt):
        dk = (code, _pos(cell))
        if dk in seen:
            return
        seen.add(dk)
        findings.append(_mk(
            params["_rule_id"], params, status=Status.FAIL, page_no=sheet.page_no,
            sheet_type=sheet.sheet_type, region=region,
            message=_fmt(msg_template, found=code, expected=job, **fmt),
            bbox=cell.bbox, found=code, expected=job, confidence=cell.confidence))

    # IDENTITY check: the drawing's own job/project/drawing-number must be this job.
    identity_was_readable = False
    for fld in params.get("identity_fields", ["job_number", "drawing_number"]):
        cell = sheet.title_block.get(fld)
        if not (cell and (cell.value or "").strip()):
            continue
        identity_was_readable = True
        v = cell.value.strip()
        # Find the job code anywhere in the field, not just at the start: FAB
        # drawing numbers are prefixed (e.g. "A-8601-141"). An anchored match
        # silently skipped those and the rule reported PASS without checking.
        m = re.search(r"(?<!\d)(\d{4})(?!\d)", v)
        code = m.group(1) if m else None
        if code is None:
            # A job code we cannot locate is a check we did not perform. Say so
            # rather than passing it silently.
            findings.append(_mk(
                params["_rule_id"], params, status=Status.NEEDS_REVIEW, page_no=sheet.page_no,
                sheet_type=sheet.sheet_type, region=Region.TITLE_BLOCK,
                message=f"NEEDS REVIEW — could not read a job number out of the "
                        f"{fld.replace('_', ' ')} \"{v}\" to compare against job {job}. "
                        f"Verify by hand.",
                bbox=cell.bbox, found=v, expected=job, confidence=0.4))
            continue
        if code != job:
            _emit(code, cell, Region.TITLE_BLOCK,
                  params.get("message_field", params["message"]), field=fld)

    # FALLBACK IDENTITY SCAN: the title block gave us nothing, so the page text is
    # all we have. Vector-only sheets land here, which is the whole point.
    if not identity_was_readable and params.get("scan_identity_when_unreadable", True):
        for region, key, cell in iter_text_cells(sheet):
            for kind, code, _off in identity_tokens(cell.value, job):
                if code == job:
                    continue
                _emit(code, cell, region,
                      params.get("message_token", params["message"]), kind=kind)

    # Optional BODY scan (default OFF in v1.0 — see docstring). Constrained to a job
    # family regex so it cannot match arbitrary part/catalog numbers like 1100182.
    if params.get("scan_body"):
        family = re.compile(params.get("job_family", r"(?<!\d)(8[0-9]{3})[-\s]?\d{3}(?!\d)"))
        for region, key, cell in iter_text_cells(sheet):
            for m in family.finditer(cell.value):
                code = m.group(1)
                if code == job:
                    continue
                _emit(code, cell, region, params["message"], token=m.group(0))

    return PrimitiveResult(findings, raw_matches=len(findings))


# --------------------------------------------------------------------------- #
# Registry
# --------------------------------------------------------------------------- #
PRIMITIVES = {
    "field_populated": field_populated,
    "field_matches_regex": field_matches_regex,
    "bom_item_sequence": bom_item_sequence,
    "sheet_count_consistency": sheet_count_consistency,
    "contamination_scan": contamination_scan,
    "fab_item_numbers_unique": fab_item_numbers_unique,
}
