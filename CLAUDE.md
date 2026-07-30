# CLAUDE.md — AutoCheck decision log

> **APPEND-ONLY.** Add freely. Never delete, rewrite, condense, or reword an
> existing entry without asking Sam first (show the exact text + why, then wait).
> An entry that looks redundant may encode something that cost real time to learn
> — e.g. the vector-text trap. Trimming for context economy is still Sam's call.

## What AutoCheck is
CLI that ingests AutoCAD-exported PDF drawings, detects **text-content errors in
the BOM and title block** (v1.0), and writes an annotated copy per sheet with red
markups + plain-language notes + a QC stamp. Package + entry point: `autocheck`.
Next milestones (do NOT architect out): math checks, then geometric checks.

## Non-negotiable principles
- **Correctness principle.** Every check on every page → exactly one of
  `PASS` / `FAIL` / `NEEDS_REVIEW`. `NEEDS_REVIEW` is first-class: stamped and
  reported as loudly as `FAIL`, never collapsed into `PASS`. The ONLY path to a
  clean stamp is affirmatively passing every applicable check.
- **The vector-text trap** (the most dangerous failure mode). Many AutoCAD PDF
  exports have ZERO extractable text and ZERO raster images — text is drawn as
  line geometry. A naive text search returns nothing and the page passes "clean".
  Any page with no usable text layer MUST be rasterized, OCR'd, and flagged
  `NEEDS_REVIEW`. It must NEVER silently pass. (Corpus proof: `8601-205-I` has
  1257 vector objects, ~70 native chars = the stamp only; its 3 real errors only
  surface via OCR.)
- **Reconciliation invariant.** `raw_matches == surviving_findings +
  suppressed_matches`, asserted per page. Failure HALTS the run (hard stop).
- **Region disambiguation.** Findings carry their `Region` — the same string can
  be a false positive in the BOM and a real error in the title block.
- **Never modify the original.** Always write a copy to the output directory.

## Two rule classes (drives the architecture)
- **Intrinsic** — answerable from the PDF alone. Built for v1.0.
- **Extrinsic** — compared against an external source of truth (`JobContext`).
  Interface built + rules wired, but NO data-source integration in v1.0. Missing
  reference data → `NEEDS_REVIEW`, never `PASS`.

## Decisions locked with Sam (interview)
- **Scope = ALL sheet types / both templates.** Vector-only + unreadable →
  OCR → `NEEDS_REVIEW`. Breadth is safe *because* the correctness principle
  prevents false clean passes.
- **Suppression rules SCRAPPED entirely** (no 300-series, no BUS SECTION). Keep
  the config-driven suppression ENGINE with an EMPTY ruleset; reconciliation still
  asserted (suppressed always 0 in v1.0).
- **Contamination = whitelist model.** The per-job YAML (`--job`) is the
  `JobContext` / whitelist (job#, customer, P.O., project, drawing-no pattern).
  Contamination rule flags any job-shaped token whose prefix ≠ the job's number.
  The old blacklist (8576/8577) becomes "not-8601".
- **Extrinsic correct answers are a manual parameter** for v1.0 (the YAML).
- **Initials** are a required CLI parameter (`--initials`). No default.
- **Stamp placement** must use empty-area detection (don't hardcode a corner);
  place only where it fits without colliding with existing text/geometry.
- **B counter** = BOM/title-block text errors; each unique surviving text error
  +1. V/G/E (View/Geometry/Engineering) stay 0 in v1.0.

## Corpus facts (measured from start.zip)
Job under test = **8601**. Customer CAPE ELECTRIC, P.O. S203726167, project
FRANKLIN FARMS 2.

**Sheet type = drawing-number suffix.** Pattern (Sam): `[JOB#]-XXX-Y[Y[Y]]` =
numeric job prefix, 3-digit run, 1–3-char type suffix. e.g. `8601-131-A5`,
`8601-011-CG`, `8601-205-I`, `8601-141F`.

Two title-block templates:
- **MAIN** nVent/Calvert (types A5, CG, I): bottom title block; BOM header
  `# · A/S/M · QTY. · U/M · DESCRIPTION · DWG. or PART No.`; A5 adds an
  `EQUIPMENT TAG` column. A/S/M legend: "A = ATTACHED  S = SHIPPED  M = MATERIAL".
  Fields: ISS / REVISION / BY / DATE / CHK / DATE (revision block); CUST; FOR;
  CUSTOMER P.O. No.; PROJECT NUMBER; DISCRETE JOB NUMBERS; drawing number
  (bottom-right); SCALE (only `NTS` allowed as a placeholder); DWG SIZE.
- **FAB** template `QR-4.04.16 Rev 4(b)` (type F): different form — "Bill of
  Material" top-center, columns `REV · DWG/PART NO · DESCRIPTION`, legend
  "A = Attached  D = Shipped Direct", multi-page "Page X of 6".

**Column key normalization** (BomRow.cells): main = item, asm, qty, um,
description, part_no, equipment_tag(A5); fab = rev, part_no, description.

**Ground truth:**
- `8601-131-A5`, `8601-011-CG`, `8601-141F` → clean (B=0, "No Issues").
- `8601-205-I` → flagged (B=3, "See highlights"). The 3 = job prefix "8600"
  printed 3× where it should be "8601" (wrong-job contamination), OCR-only.
- Corpus PDFs are the AGENT's stamped OUTPUTS; copied into corpus/ under their
  pre-stamp input names. So they already carry one stamp — AutoCheck adds its own
  on top. Fine for findings regression (expected/*.json lists findings, not the
  stamp). Get true unstamped originals later if convenient.

**Date formats:** revision block uses `M/D/YY` (e.g. 5/21/26); the QC stamp uses
`MM/DD/YYYY` (e.g. 07/20/2026).

## Stamp geometry (measured from reference; reference wins if it ever disagrees)
Helvetica REGULAR, 12 pt, red (1,0,0); rectangle stroke 0.5 pt, no fill.
- BOX 1 (approval) 107.2 × 48.1 pt. Lines: "Checked By: <INITIALS>" /
  "Date: <MM/DD/YYYY>" / status ("No Issues" clean | "See highlights" flagged).
- BOX 2 (counts) 38.2 × 61.9 pt, sits right of Box 1, offset +107.4 pt in x and
  −7.6 pt in y (extends 7.6 above Box 1 top, 6.2 below its bottom). Lines: B / V /
  G / E.
- Text inset 4.3 pt from box left; first baseline at box-top + 14.8 pt; line
  spacing 13.8 pt. Combined footprint 145.6 × 61.9 pt (top = Box 2's top).
- CONFIRMED against `8601-131-A5`: Box1 text x=209.3, Box2 text x=316.7 (Δ107.4),
  baselines 44.9/58.7/72.5 (Δ13.8), Box2 top line 37.3 = 44.9−7.6.
- Highlight box on a hit: rect padded 2 pt horizontal / 1 pt vertical, stroke
  1.5 pt, red. (v1.0 uses real annotation objects, not flattened draws —
  `add_rect_annot` + `add_text_annot`; `--flatten` for archival copies.)

## Output naming
- Clean:   `<original name> checked by <INITIALS>.pdf`
- Flagged: `<original name> COMMENTS by <INITIALS>.pdf`
- Casing: suffix all lowercase EXCEPT the initials and the word "COMMENTS".

## Architecture (six decoupled layers)
1. **ingest** — recursive PDF discovery incl. inside ZIPs; per-page text-layer
   classification; sheet-type classification.
2. **extract** — the normalized `Sheet` document model (`models.py`). Not raw
   strings. Every value = a `Cell` with bbox + confidence. THE most important
   design decision; math + geometry read from it.
3. **reference** — `JobContext` behind a provider interface (manual YAML + file
   CSV/Excel stub).
4. **rules** — declarative YAML rule defs; engine emits `Finding`s, never draws;
   reconciliation invariant enforced.
5. **report** — annotated PDF + per-run JSON findings + run summary + appended
   comment-summary page.
6. **cli** — typer: `check`, `rules list`, `rules test`, `verify`.

## The frozen contract (`src/autocheck/models.py`)
Freeze before writing many rules. Key types: `Sheet`, `Cell`, `BomRow`,
`TextSpan`, `Finding` (status FAIL|NEEDS_REVIEW only), `CheckOutcome` (records
PASS explicitly), `JobContext`, `Reconciliation` (+`ReconciliationError`),
`PageReport`/`DocumentReport` (`is_clean` = every page PASS). Enums: `Status`,
`TextLayer`, `TemplateFamily`, `Region`, `Severity`, `RuleClass`, `IssueCategory`.
`Sheet.geometry` is RESERVED for the next milestone — do not remove.

## Environment / setup gotchas
- Fresh box has NO Python PDF/OCR libs and NO tesseract binary. Install:
  `pip install -e .` (deps in pyproject) AND `apt-get install -y tesseract-ocr`
  (the `pytesseract` pip package is only a wrapper — the binary is separate).
  Confirmed working: pymupdf 1.28, pydantic 2.13, tesseract 5.3.4, Python 3.11.15.
- OCR render scale: PyMuPDF matrix 4× ≈ 288 dpi; convert OCR pixel boxes back to
  PDF points by dividing by the scale.

## Commands
- `pip install -e .` then `autocheck check <path-or-zip> --initials SS --job corpus/job8601.yaml --out ./out`
- `autocheck rules list` / `autocheck rules test` / `autocheck verify corpus/`
- Tests: `pytest`
