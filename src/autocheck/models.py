"""AutoCheck document model and Finding schema — THE FROZEN CONTRACT.

Every other layer reads and writes these types. The extraction layer produces a
normalized ``Sheet`` (never raw strings); the rule engine consumes ``Sheet`` +
``JobContext`` and emits ``Finding`` / ``CheckOutcome``; the report layer draws
from ``Finding.bbox`` and ``Finding.message``.

Design invariants (do not weaken without sign-off — see CLAUDE.md):
  * Every extracted value is a ``Cell`` carrying a bbox + confidence. bbox makes
    markup possible; confidence drives NEEDS_REVIEW.
  * Every check resolves to exactly one ``Status``: PASS / FAIL / NEEDS_REVIEW.
    NEEDS_REVIEW is first-class and must never collapse into PASS.
  * Findings know their ``Region`` (title_block vs bom vs ...) — region
    disambiguation is required (the same string can be a false positive in the
    BOM and a real error in the title block).
  * ``geometry`` is reserved on ``Sheet`` for the next milestone; math/geometry
    rules will read from this same model without a rewrite.
"""

from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# --------------------------------------------------------------------------- #
# Enums
# --------------------------------------------------------------------------- #
class Status(str, Enum):
    """The result of a single check on a single page. Exactly one, always."""

    PASS = "PASS"
    FAIL = "FAIL"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class TextLayer(str, Enum):
    """How readable a page's text is — the vector-text trap lives here."""

    NATIVE_TEXT = "native_text"   # real extractable characters
    RASTER_SCAN = "raster_scan"   # scanned image, needs OCR
    VECTOR_ONLY = "vector_only"   # CAD glyphs drawn as line geometry, needs OCR


class TemplateFamily(str, Enum):
    """Which title-block/BOM template a sheet uses — drives which extractor runs."""

    MAIN = "main"        # nVent/Calvert template (A5, CG, I ...)
    FAB = "fab"          # QR-4.04.16 fabrication template (F ...)
    UNKNOWN = "unknown"  # unrecognized -> NEEDS_REVIEW, never a silent pass


class Region(str, Enum):
    """Where on the sheet a value / finding came from."""

    TITLE_BLOCK = "title_block"
    BOM = "bom"
    REVISION_BLOCK = "revision_block"
    DETAIL = "detail"
    NOTES = "notes"
    UNKNOWN = "unknown"


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class RuleClass(str, Enum):
    INTRINSIC = "intrinsic"   # answerable from the PDF alone
    EXTRINSIC = "extrinsic"   # needs an external source of truth (JobContext)


# Issue-category buckets for the stamp's second box (B/V/G/E).
# v1.0 populates B only; the rest are reserved and stay 0.
class IssueCategory(str, Enum):
    BOM = "B"           # BOM / title-block text errors  (v1.0)
    VIEW = "V"          # reserved
    GEOMETRY = "G"      # reserved
    ENGINEERING = "E"   # reserved


# --------------------------------------------------------------------------- #
# Geometry
# --------------------------------------------------------------------------- #
class BBox(BaseModel):
    """Axis-aligned bounding box in PDF points (origin top-left, y grows down)."""

    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def width(self) -> float:
        return self.x1 - self.x0

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    def padded(self, dx: float, dy: float) -> "BBox":
        return BBox(x0=self.x0 - dx, y0=self.y0 - dy, x1=self.x1 + dx, y1=self.y1 + dy)

    def union(self, other: "BBox") -> "BBox":
        return BBox(
            x0=min(self.x0, other.x0),
            y0=min(self.y0, other.y0),
            x1=max(self.x1, other.x1),
            y1=max(self.y1, other.y1),
        )

    def as_tuple(self) -> tuple[float, float, float, float]:
        """(x0, y0, x1, y1) — directly consumable by fitz.Rect."""
        return (self.x0, self.y0, self.x1, self.y1)

    @classmethod
    def from_tuple(cls, t) -> "BBox":
        return cls(x0=t[0], y0=t[1], x1=t[2], y1=t[3])


# --------------------------------------------------------------------------- #
# Extracted values
# --------------------------------------------------------------------------- #
class Cell(BaseModel):
    """A single extracted value with its location and how sure we are of it.

    ``confidence`` in [0, 1]. Low confidence (e.g. weak OCR) must drive the
    consuming rule to NEEDS_REVIEW, never PASS.
    ``source`` is free text describing provenance: "native", "ocr", "derived".
    """

    value: Optional[str] = None
    bbox: Optional[BBox] = None
    confidence: float = 1.0
    source: str = "native"

    @property
    def is_blank(self) -> bool:
        return self.value is None or self.value.strip() == ""


class TextSpan(BaseModel):
    """A raw positioned text run — the rule-agnostic fallback layer."""

    text: str
    bbox: BBox
    source: str = "native"
    confidence: float = 1.0


class BomRow(BaseModel):
    """One BOM line. ``cells`` is keyed by normalized column name.

    Column keys for the main template: item, asm, qty, um, description,
    part_no, equipment_tag (A5 only). Fab template: rev, part_no, description.
    ``row_no`` is the parsed item number when present (may differ from list index).
    """

    row_no: Optional[int] = None
    cells: dict[str, Cell] = Field(default_factory=dict)
    bbox: Optional[BBox] = None


# --------------------------------------------------------------------------- #
# The normalized sheet — the heart of the system
# --------------------------------------------------------------------------- #
class Sheet(BaseModel):
    """A normalized, rule-agnostic representation of one PDF page.

    Rules read this; they never touch the raw PDF. Math and geometry checks
    (next milestone) will read this same object — ``geometry`` is reserved now.
    """

    page_no: int                                   # 0-based page index
    source_path: str                               # originating PDF path
    sheet_type: str = "UNKNOWN"                    # drawing-number suffix code, e.g. "A5"
    template: TemplateFamily = TemplateFamily.UNKNOWN
    text_layer: TextLayer = TextLayer.NATIVE_TEXT
    page_width: float = 0.0
    page_height: float = 0.0
    is_bom_sheet: bool = False
    # True for a page AutoCheck itself appended (the findings summary). It is
    # our own report, not a drawing under test, so it is excluded from checking.
    is_report_page: bool = False

    title_block: dict[str, Cell] = Field(default_factory=dict)
    bom_rows: list[BomRow] = Field(default_factory=list)
    text_spans: list[TextSpan] = Field(default_factory=list)

    # Extraction confidence for the sheet as a whole. Rules and the engine use
    # this to force NEEDS_REVIEW when the sheet could not be read with confidence
    # (e.g. vector_only -> OCR, or unrecognized template).
    extraction_confidence: float = 1.0
    extraction_notes: list[str] = Field(default_factory=list)

    # geometry: list[...] = []   # RESERVED — next milestone. Do not remove.


# --------------------------------------------------------------------------- #
# Reference data (extrinsic source of truth)
# --------------------------------------------------------------------------- #
class JobContext(BaseModel):
    """What a drawing is validated against. All fields optional.

    A partially-populated JobContext is normal. Every extrinsic rule declares the
    fields it needs and self-disables to NEEDS_REVIEW (never PASS) when they are
    absent. For v1.0 this is the per-job YAML whitelist (manual provider).
    """

    job_number: Optional[str] = None                      # e.g. "8601"
    customer: Optional[str] = None                        # e.g. "CAPE ELECTRIC"
    project_name: Optional[str] = None                    # e.g. "FRANKLIN FARMS 2"
    customer_po: Optional[str] = None                     # e.g. "S203726167"
    drawing_number_pattern: Optional[str] = None          # regex; default derived from job_number
    current_revision: Optional[str] = None
    discrete_job_numbers: list[str] = Field(default_factory=list)

    # Reserved extrinsic sources — stay None in v1.0 (no data-source integration),
    # which makes every extrinsic rule bound to them self-disable to NEEDS_REVIEW
    # and report as SKIPPED. Wiring these is the next-milestone job.
    expected_bom: Optional[list[dict]] = None             # engineering BOM
    work_order: Optional[dict] = None                     # job#/customer source of truth
    job_spec: Optional[dict] = None                       # ratings source of truth

    def has(self, *fields: str) -> bool:
        """True only if every named field is populated (non-empty)."""
        for f in fields:
            v = getattr(self, f, None)
            if v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, list) and not v):
                return False
        return True


# --------------------------------------------------------------------------- #
# Findings and check outcomes
# --------------------------------------------------------------------------- #
class Finding(BaseModel):
    """A single problem (or thing needing review) on a page.

    Findings are emitted by rules and never draw anything. status is FAIL or
    NEEDS_REVIEW (a PASS produces a CheckOutcome with no Finding). ``message`` is
    plain shop language for a designer, e.g.:
        TITLE BLOCK — Job number reads "8600" but this drawing belongs to job
        8601. Correct the job number field.
    """

    rule_id: str
    title: str
    severity: Severity = Severity.ERROR
    rule_class: RuleClass = RuleClass.INTRINSIC
    category: IssueCategory = IssueCategory.BOM
    status: Status  # FAIL or NEEDS_REVIEW (validated below)

    page_no: int
    region: Region = Region.UNKNOWN
    sheet_type: str = "UNKNOWN"
    bbox: Optional[BBox] = None

    message: str
    expected: Optional[str] = None
    found: Optional[str] = None
    confidence: float = 1.0

    # Suppression bookkeeping (engine present, ruleset EMPTY in v1.0).
    suppressed: bool = False
    suppressed_reason: Optional[str] = None

    def model_post_init(self, __context) -> None:
        if self.status not in (Status.FAIL, Status.NEEDS_REVIEW):
            raise ValueError(
                f"Finding.status must be FAIL or NEEDS_REVIEW, got {self.status}"
            )

    @property
    def dedup_key(self) -> tuple:
        """Identity for 'unique text error' counting (the stamp's B counter).

        Keyed by LOCATION, not value: three separate '8600' tokens printed at
        three spots on a sheet are three distinct errors (205-I -> B=3), while the
        same printed token caught twice by overlapping detectors (same bbox) counts
        once. Falls back to found/message text when no bbox is available.
        """
        loc = (round(self.bbox.x0), round(self.bbox.y0)) if self.bbox else (self.found or self.message)
        return (self.rule_id, self.page_no, self.region.value, loc)


class CheckOutcome(BaseModel):
    """The result of applying one rule to one page. Records PASS explicitly so a
    clean stamp can only ever come from affirmatively passing every check —
    silence is never treated as PASS."""

    rule_id: str
    page_no: int
    status: Status
    finding: Optional[Finding] = None
    skipped_reason: Optional[str] = None  # why a rule self-disabled (extrinsic w/o data)
    # How many things the rule actually LOOKED AT. 0 means it ran, found nothing
    # wrong, and examined nothing — a vacuous PASS. None means the primitive does
    # not count (a single-field check either read the field or reported that it
    # could not). Independent verification found IC-BOM-ITEM-SEQ reporting an
    # affirmative PASS on all six FAB pages having inspected zero rows, while the
    # run summary listed it under "Rules run" — the same hollow-pass failure
    # CLAUDE.md already records once, moved from the sheet level to the rule
    # level. A PASS that examined nothing must be visible as such.
    examined: Optional[int] = None


class Reconciliation(BaseModel):
    """Per-page reconciliation of a scanning rule: the hard invariant.

    ``raw_matches == surviving_findings + suppressed_matches`` must hold for every
    page. Failure halts the run (see engine). v1.0 ships zero suppression rules,
    so ``suppressed_matches`` is always 0, but the invariant is still asserted.
    """

    page_no: int
    rule_id: str
    raw_matches: int
    surviving_findings: int
    suppressed_matches: int

    @property
    def ok(self) -> bool:
        return self.raw_matches == self.surviving_findings + self.suppressed_matches

    def require(self) -> None:
        if not self.ok:
            raise ReconciliationError(
                f"Reconciliation failed on page {self.page_no} rule {self.rule_id}: "
                f"raw={self.raw_matches} != surviving={self.surviving_findings} "
                f"+ suppressed={self.suppressed_matches}"
            )


class ReconciliationError(RuntimeError):
    """Raised when the per-page reconciliation invariant is violated. Hard stop."""


# --------------------------------------------------------------------------- #
# Run-level containers
# --------------------------------------------------------------------------- #
class PageReport(BaseModel):
    """All outcomes for a single page, plus the sheet-level review verdict."""

    page_no: int
    sheet_type: str = "UNKNOWN"
    template: TemplateFamily = TemplateFamily.UNKNOWN
    text_layer: TextLayer = TextLayer.NATIVE_TEXT
    outcomes: list[CheckOutcome] = Field(default_factory=list)
    reconciliations: list[Reconciliation] = Field(default_factory=list)

    @property
    def findings(self) -> list[Finding]:
        return [o.finding for o in self.outcomes if o.finding is not None]

    @property
    def fail_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.status is Status.FAIL]

    @property
    def review_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.status is Status.NEEDS_REVIEW]

    @property
    def b_count(self) -> int:
        """Unique surviving BOM/title-block ERRORS — the stamp B counter.

        Counts unique FAIL findings only (concrete errors), matching the reference
        stamp (e.g. 205-I -> B=3). NEEDS_REVIEW does NOT inflate B; it keeps the
        sheet from being clean via ``page_status`` and shows in the stamp status
        line instead. Deduped by Finding.dedup_key.
        """
        keys = {f.dedup_key for f in self.findings if f.status is Status.FAIL and not f.suppressed}
        return len(keys)

    @property
    def review_count(self) -> int:
        """Unique NEEDS_REVIEW findings — surfaced in the stamp status, not in B."""
        keys = {f.dedup_key for f in self.findings if f.status is Status.NEEDS_REVIEW and not f.suppressed}
        return len(keys)

    @property
    def page_status(self) -> Status:
        """Sheet verdict. FAIL if any FAIL; else NEEDS_REVIEW if any; else PASS."""
        if any(f.status is Status.FAIL for f in self.findings):
            return Status.FAIL
        if any(f.status is Status.NEEDS_REVIEW for f in self.findings):
            return Status.NEEDS_REVIEW
        return Status.PASS


class DocumentReport(BaseModel):
    """Everything AutoCheck concluded about one PDF file."""

    source_path: str
    page_reports: list[PageReport] = Field(default_factory=list)

    @property
    def all_findings(self) -> list[Finding]:
        return [f for p in self.page_reports for f in p.findings]

    @property
    def b_count(self) -> int:
        """Total unique surviving FAIL text errors across the document (stamp B)."""
        keys = {
            f.dedup_key
            for p in self.page_reports
            for f in p.findings
            if f.status is Status.FAIL and not f.suppressed
        }
        return len(keys)

    @property
    def review_count(self) -> int:
        """Total unique NEEDS_REVIEW findings across the document."""
        keys = {
            f.dedup_key
            for p in self.page_reports
            for f in p.findings
            if f.status is Status.NEEDS_REVIEW and not f.suppressed
        }
        return len(keys)

    @property
    def is_clean(self) -> bool:
        """Clean == every page affirmatively PASSED. Any FAIL or NEEDS_REVIEW is
        not clean. The only path to a clean stamp."""
        return all(p.page_status is Status.PASS for p in self.page_reports) and bool(
            self.page_reports
        )

    @property
    def document_status(self) -> Status:
        if any(p.page_status is Status.FAIL for p in self.page_reports):
            return Status.FAIL
        if any(p.page_status is Status.NEEDS_REVIEW for p in self.page_reports):
            return Status.NEEDS_REVIEW
        return Status.PASS
