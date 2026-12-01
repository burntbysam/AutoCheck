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

## Verification findings (independent verifier, 2026-07-30) — lessons that cost time

**The vector-text trap has a HYBRID form, and an absolute char threshold does not
catch it.** The first implementation classified `vector_only` when native chars
< 200 AND drawings > 400. Independent verification took the real `8601-205-I`
(wrong-job "8600" printed 3x in geometry), overlaid a native-text title block to
~200 chars, and it classified `native_text` with confidence 1.0 and earned a full
`checked by SS / No Issues / B=0` clean stamp. AutoCAD produces exactly this
hybrid routinely: TrueType title block exports as real text, SHX body exports as
line geometry. **Fix: the primary test is spatial COVERAGE** — split the page into
a 6x6 grid and compare cells containing native text against cells containing
vector geometry. Measured: trap 0.06, hybrid 0.25, lowest legitimate sheet
(011-CG) 1.21, 131-A5 1.33, 141F 3.09. Threshold 0.60. The chars-per-drawing
ratio (threshold 0.20) is kept as a second, independent test. Either one firing
means `vector_only`. Locked by `tests/test_vector_trap.py`.

**Defense in depth: classification must not be the only gate.** `extract_sheet`
now also drops confidence to 0.4 when a template is recognized but its identity
fields (`job_number` / `drawing_number`) could not actually be read — if we could
not read the fields that define the template, we did not read the sheet.

**A green corpus result can be hollow.** `8601-141F` passed clean while only ONE
rule (IC-SHEET-COUNT) substantively checked anything across six pages: the
title-block rules are scoped `templates:[main]` so none apply to FAB, and
`IC-BOM-ITEM-SEQ` was a structural no-op because FAB item numbers are
alphanumeric (`A.0100`) so `row_no` is never parsed — it returned an affirmative
PASS having examined zero rows. FAB sheets now report extraction_confidence 0.5
and route to NEEDS_REVIEW. To earn a real PASS, FAB needs alphanumeric item-number
parsing and FAB-scoped title-block rules. **Count rules that substantively ran,
not sheets that came back green.**

**Anchored regexes skip silently and report PASS.** `re.match(r"(\d{4})")` on the
drawing number never matched FAB's `A-8601-141`, so CONTAM-JOB recorded PASS
without performing any check. Now uses `re.search`, and a job code that cannot be
located at all yields NEEDS_REVIEW, not silence.

**A warning that always fires is not a warning.** The run summary's PARTIAL banner
fired on every run because extrinsic checks are always absent in v1.0, training
readers to ignore it. Skips are now split: "Checks NOT PERFORMED on these sheets"
(real alarm, drives the banner) vs "Extrinsic checks unavailable in v1.0" (a
standing footnote that does not).

**Other fixes from the same pass:** `build_run_summary` was being called with
`RuleDef` objects and the `JobContext` instead of rule-ID lists, so the section
answering "what didn't get checked" printed populated context fields as missing;
summary-page row separators were drawn through the next row's text; bbox-less
page notes all stacked at one anchor so six findings rendered as one icon; a
stamp that could not be placed clear of content set `fallback=True` with a
"MANUAL REVIEW advised" note that was never surfaced anywhere (141F ships with a
stamp cutting through `*CAL8601N141*`) — now echoed to the CLI and the run
summary; `run_summary.txt` had a fixed name so a second run silently overwrote
the first (now timestamped); the findings JSON was written twice.

**The reconciliation invariant is currently tautological.** Every primitive
returns `raw_matches == len(findings)` and suppression is empty, so
`raw == surviving + suppressed` holds by identity. It is correctly wired and
`require()` does raise when unbalanced, but it proves nothing about v1.0. It earns
its keep when suppression rules or batched primitives land.

**Still unexercised by this corpus:** the red-rectangle markup path (zero `Square`
annotations produced — no FAIL finding with a bbox exists in the corpus) and
`--flatten`. Do not trust either until a drawing with a locatable text error is
added.

## UI + packaging (Windows 11 is the only target platform — Sam, confirmed)

**UI = Tkinter, deliberately.** It ships with Python, so the installer never has
to fetch a UI toolkit, and PyInstaller bundles it cleanly. `src/autocheck/gui.py`.
Shop-floor rules: plain language (`CLEAN` / `ERRORS FOUND` / `NEEDS REVIEW`, never
rule ids); NEEDS REVIEW is amber and NEVER green — a sheet we could not read must
not look approved; the run happens on a worker thread so the window never
freezes; initials are required before the button enables.

**`pipeline.py` is shared by the CLI and the GUI.** Both call `run_check`. Do not
add checking logic to either front end — they must not drift apart.

**Why not rewrite in C# (asked 2026-07-30).** The value is the PDF engine, not the
UI. The vector-trap defense depends on vector-object introspection
(`get_drawings()`) plus annotation writing plus page rendering — PyMuPDF does all
three. In .NET: iText7 is AGPL (paid licence for shop use), PdfPig is weaker at
vector introspection and annotation writing, PDFium has a thin annotation API. A
rewrite would rebuild the trap detection on a weaker foundation and re-learn every
lesson in this file. The real Windows pain was the Python prerequisite, and
PyInstaller solves that without touching the engine.

**Packaging: single self-contained `AutoCheck.exe`** (`installer/AutoCheck.spec`
+ `installer/launcher.py`). Removes Python, winget, PATH edits and Administrator
from the install entirely. PyInstaller does NOT cross-compile, so the Windows
build happens on a real Windows runner
(`.github/workflows/build-windows.yml`) or via `installer/build-exe.ps1`.
Tesseract is EMBEDDED when `AUTOCHECK_BUNDLE_TESSERACT` points at an install dir,
giving a build with no external prerequisites at all.

**Packaging gotchas (found by actually building, not by reading docs):**
- The rule YAMLs are loaded from the package directory at runtime and are NOT
  picked up by static analysis. They must be listed in `datas` or the frozen app
  ships with ZERO rules — and a zero-rule build reports every drawing as CLEAN.
  That is the worst possible failure for this tool, so `launcher.py` refuses to
  start when `load_rules()` is empty, and `--selftest` asserts the count.
- Rule primitives are resolved by NAME from YAML, so the modules need explicit
  `hiddenimports`.
- `--selftest [path] [job]` verifies a build end to end (rules, PDF engine, OCR,
  Tk, and a real check). CI, `build-exe.ps1` and `install-exe.ps1` all run it and
  refuse to ship/finish on failure. The engine verdict is tracked separately from
  the Tk verdict: checking drawings does not need a window, so a missing Tk must
  not hide whether the engine works.
- Validated by building a real binary on Linux (68 MB, self-test OK end to end
  including OCR on the vector-only sheet) before ever writing the Windows CI.

**Two Windows-ONLY packaging bugs, invisible on Linux, found by the CI self-test
on its first run (build succeeded, self-test failed with zero output):**
- **A GUI-subsystem binary has NO stdout.** With `console=False`, `sys.stdout` is
  `None` and the first `print()` raises, so `--selftest` died having produced not
  one line. `launcher.py` now calls `AttachConsole(-1)` on Windows to attach to
  whoever launched it, falls back to a null sink rather than crashing, routes
  every line through a writer that cannot fail, and ALSO writes the report to
  `%TEMP%\AutoCheck-selftest.txt` (a windowed build's console output can be lost
  depending on how it was launched).
- **PowerShell does not WAIT for a GUI-subsystem executable**, so `$LASTEXITCODE`
  after `.\AutoCheck.exe --selftest` was meaningless. This one is worse than the
  crash: a genuinely broken build would have *silently passed* the check in
  `install-exe.ps1` and `build-exe.ps1` — the self-test would have been
  decorative. All three callers now use `Start-Process -Wait -PassThru` and read
  `.ExitCode`, with stdout redirected so the report still prints. Locked by
  `tests/test_pipeline.py::test_selftest_survives_a_windowed_build_with_no_stdout`.
- Lesson: a verification step that cannot fail is worse than no verification
  step. Prove the check itself can go red before trusting it.

**CONFIRMED GREEN on a real windows-latest runner** (run #2): exe built,
self-tested against known_good AND known_bad, test suite passed, artifact
`AutoCheck-windows` (~135 MB with Tesseract embedded) uploaded.

**Delivery = ONE file, needed alone (Sam, confirmed).** The download is the bare
`AutoCheck.exe` from a GitHub Release (tag `windows-latest-build`, so the link
`releases/latest/download/AutoCheck.exe` never goes stale). CI artifacts are
always zipped and need a login, so they are kept only for build history — the
Release is the deliverable. The release body carries the size + SHA256.
- **Nothing may sit beside the exe.** In particular the per-job YAML is no longer
  required: job number / customer / project / P.O. are typed into the window,
  remembered per user in `%APPDATA%\AutoCheck\settings.json` (`settings.py`), and
  `pipeline.run_check` accepts a `JobContext` directly as well as a path. Job
  files still exist for sharing — "Open job file…" / "Save job file…" in the
  window, and `--job` on the CLI — but are optional everywhere.
- Settings live in the user profile, never next to the exe: it may run from a USB
  stick or a read-only folder, and loading/saving them never raises.
- A blank job number is allowed but warns, and routes the job checks to
  NEEDS_REVIEW rather than passing them.

## Updating (`updater.py`, `version.py`) — repo went PUBLIC 2026-07-30

**A bad update is far worse than no update.** This tool's whole value is that a
clean stamp means something, so an auto-update that shipped a build with zero
rules would report every drawing CLEAN — the worst outcome in the project.
Therefore a downloaded binary is NEVER swapped in until it BOTH:
1. matches the SHA256 published in the manifest, and
2. passes its OWN `--selftest` (exit 0 AND "RESULT: OK" in the output).
Both gates are pinned by `tests/test_updater.py` (tampered download refused;
build that fails its self-test refused; exit-0-but-not-OK refused).

- **Check on start, install on click.** The check runs on a background thread and
  never blocks the window. A QC tool must not replace itself underneath someone
  mid-run, so the install is one button, and it refuses while a run is going.
- **Offline is normal, not an error.** No network / no manifest / malformed
  manifest => silently no update. Never nag a shop PC.
- **Build id, not version string, is the comparison.** `build_info.json` is
  written by CI (`<run_number>.<short sha>`) and bundled into the exe, so a
  rebuild of the same version is still recognised as newer. A build without it
  (running from source) reports `dev` and never auto-updates.
- **Update source is configurable**: `AUTOCHECK_UPDATE_URL` env var, or the
  `update_url` setting, else the public GitHub release `latest.json`. It accepts
  an https URL **or** a plain path / UNC share
  (`\\server\share\autocheck\latest.json`) — usually what a shop actually wants.
  A relative `url` in the manifest resolves next to the manifest.
- **Windows cannot overwrite a running exe**: `apply_update` writes a detached
  `.cmd` that waits for the PID to exit, swaps the file, relaunches, deletes
  itself. A non-writable install dir raises a clear message instead of failing
  silently.
- CI publishes `latest.json` as a SECOND release asset. Humans still download
  only `AutoCheck.exe`; the manifest exists purely for installed copies.

**CORRECTION to the delivery entry above** (which says the download link is
`releases/latest/download/AutoCheck.exe` — that was WRONG, left in place per the
append-only rule). Two problems with `/releases/latest/`:
1. GitHub deliberately EXCLUDES prereleases from it, and the release was being
   published with `prerelease: true`, so the link 404'd. Confirmed live:
   `curl .../releases/latest/download/latest.json` returned "Not Found".
2. Even without that, `/latest/` drifts to any future tagged version, which is
   not what "the current Windows build" means.
Fixed: the release is no longer a prerelease (`make_latest: true`), and every
link — `DEFAULT_UPDATE_URL`, the README, the manifest's own `url` — uses the
FIXED tag `releases/download/windows-latest-build/…`. Pinned by
`tests/test_updater.py::test_default_update_url_does_not_rely_on_releases_latest`.

**Windows CI run #4 failed on a NON-PORTABLE TEST, not a product bug.** The
updater tests faked a downloaded binary with a `#!/bin/sh` stub; Windows cannot
execute that and raised `WinError 216`. The product did the right thing — it
REFUSED the update — but the test asserted the refusal *reason* string. A real
executable cannot be faked portably, so the self-test verdict logic is now tested
by simulating the child process (`monkeypatch` on `subprocess.run`), and the
"cannot run at all" case is tested with an inert file. Lesson: test the decision,
not the shell.

**Run #5 failed on SCRIPT INJECTION, in our own workflow.**
`${{ github.event.head_commit.message }}` was interpolated straight into the
PowerShell body, so the previous commit's quotes and newlines became code
("Unexpected token 'Not'"). The breakage was the harmless symptom — the real
problem is arbitrary text reaching a script that runs on the build machine. Fixed
by passing it through `env:` and reading `$env:HEAD_COMMIT_MESSAGE`; NEVER inline
untrusted text in a `run:` block. Every other interpolation in the workflow was
audited and comes from steps outputs / `github.sha` / `github.repository` /
`github.run_number` / secrets. The fixing commit deliberately contained quotes and
newlines so a green run proved the fix.

**Run #6 GREEN — the update chain is verified against the LIVE release.**
Published: `AutoCheck.exe` (129.6 MB) + `latest.json`, tag `windows-latest-build`,
`prerelease: false`. Verified from a clean machine with NO env override, i.e. the
shipping default URL: manifest fetched unauthenticated in ~2s, update detected
(`1.0.0 build 6.eeb43fc`), the real 129.6 MB binary downloaded, and its SHA256
MATCHED the published value; the payload is a genuine `MZ` PE executable.
**Still unproven:** running the Windows binary's `--selftest` from the updater and
the Windows self-replacement (detached helper waits for the PID, swaps, relaunches).
Those need two published builds and a real Windows box — install build N, let CI
publish N+1, click Update now.

## Commands
- `pip install -e .` then `autocheck check <path-or-zip> --initials SS --job corpus/job8601.yaml --out ./out`
- `autocheck rules list` / `autocheck rules test` / `autocheck verify corpus/`
- Tests: `pytest`

## FIRST REAL PRODUCTION RUN (Sam, 61 drawings, job 8601, 2026-08-03)

The 4-drawing corpus had been reporting **"3/4 passing"** for weeks. That number
was hiding the only line that mattered: **`recall 0/1`** — the single drawing with
known errors detected NONE of them. A whole-job run made it unmissable.
**Lesson: a pass-rate over drawings is the wrong headline. Recall over KNOWN
ERRORS is the headline.** `verify` printed both; I read the wrong one.

Run: 61 documents → 35 clean, 2 FAIL, 24 NEEDS_REVIEW, 1 file lost to an error.

**1. Windows cp1252 mojibake — every markup, every sheet, invisible on Linux.**
The rule YAMLs are UTF-8 and every message contains an em dash; `Path.read_text()`
with no `encoding=` uses the LOCALE encoding, which is cp1252 on a stock Windows
box. Sam's PDFs read `BOM â€” Item number(s) 1 are missing`. Fixed in
`rules/loader.py`, `reference/context.py`, `verify.py`, `pipeline.py`. The
regression guard is STATIC and AST-based (`tests/test_encoding.py`): it fails on
ANY `read_text`/`write_text`/`open` without an explicit encoding, so it pins the
class, not the instance. A line-window regex version of that check produced both
false negatives (the kwarg is routinely 13 lines below the paren) and false
positives (`fitz.open`), which is why it parses the AST. It immediately found two
more: `updater.py` and — a real bug — `launcher.py`'s console fallback stream,
which would have raised on the first em dash and killed the self-test report,
recreating the CI-run-#1 "zero output" failure. That stream is now
`encoding="utf-8", errors="replace"`: a character we cannot render costs one "?",
never the verdict.

**2. Vector-only sheets received ZERO content checking.** `CONTAM-JOB`'s body scan
was OFF by default (a deliberate v1.0 call to avoid false positives on legitimate
cross-job part references), and on a vector-only sheet the title block does not
exist as text — so the rule had nothing to look at and recorded "sheet not
confidently readable". 11 of the 61 sheets were in this class, including 205-I.
The engine was NOT the problem: it does run every rule on a low-confidence sheet
and only downgrades the PASS. The rule simply had no data.
Fix: `conditions.identity_tokens()` + a fallback scan that runs **only when the
title block's identity fields could not be read**. That is not a relaxation of the
false-positive rule, it is the same rule applied to the only available source.
Three shapes carry a job code on these drawings: `8600-205-I` (drawing number),
`CAL8600N071CG` (nVent tag), and a bare `8600`. The first two are unambiguous job
positions; a BARE 4-digit token counts only if it is in the job's own numeric
family, because the same shape matches alloy **3003** (aluminium, appears 3x on
201-I) and the year **2026** (AutoCheck's OWN stamp date, on every sheet it has
already touched). Measured: 3/3 on 205-I, 0 false positives on 201-I and 203-I.
The family is derived from the job number's first digit — nothing is pinned to 8.

**3. Tesseract's DEFAULT page-segmentation mode is wrong for drawings.** psm 3
("fully automatic") assumes prose and found 1 of the 3 errors on 205-I. psm 11
("sparse text, no particular order") describes an engineering drawing exactly and
finds all 3. But psm 11 DROPS things psm 3 keeps, including the customer P.O.
`$203726167` and most dimension callouts — neither is a superset, so `ocr_page`
now runs both and merges by overlapping bbox (~3s/page vs 2.2s). OCR also reads
hyphens as em dashes, so `8600—205—I` never matched the drawing-number pattern;
dash variants are normalised. Without that the code is still caught, but only by
the weak bare-token path — a foreign job OUTSIDE the family (7412-205-I) would be
missed outright.

**4. AutoCheck accused a correct drawing — the worst possible bug.** `8601-011-CF`
was one of only two FAILs in the whole run: "Item number(s) 1 are missing from the
sequence". Item 1 is plainly on the drawing (`1 · S · 12 · EA · FLEX CONNECTOR,
1200MCM · 8601-202-I`). Line grouping is purely geometric, so a dimension callout
`27"` printed out in the VIEW (x=892, nowhere near the BOM at x=1156) landed on
the header's line and dragged its y1 from 562.94 to 568.08 — below row 1's y0 of
564.89. The candidate filter `w.y0 > header.y1 - 1` then deleted row 1, and the
sequence rule dutifully reported it missing. Fixed with `_header_bottom()`, which
measures only the header LABEL words. The regression test rebuilds the exact
measured geometry, and **it was verified to go red when the fix is reverted** —
the first version of that test passed either way and was therefore worthless.

**5. Sticky-note icons were drawn ON TOP of the text they flag.** A ~20pt opaque
icon anchored at the box's top-left corner covered the "8" of 8600, the entire
PROJECT NUMBER value, and the "CAL" of the tag. The designer could see something
was wrong but not what. Icons now go beside the box (left, else right, else above,
else below), clamped to the page.

**6. A drawing was LOST because its previous output was open in a PDF viewer.**
MuPDF surfaced it as `FzErrorSystem: code=2: cannot remove file ...: Permission
denied` and the document was dropped. Now recognised and saved as `... (2).pdf`
with a plain-language note, reported in its own run-summary section. Unrelated
save failures still propagate.

**7. FAB sheets — the LARGEST category — were not checked at all.** 13 of 61
documents (~70 pages). The FAB item column (`ITEM NO`) was never extracted, so
`row_no` was always None; combined with title-block rules scoped `templates:[main]`
this is the "hollow PASS" recorded above. Now: the ITEM NO band is read (anchored
on the `ITEM` header word, filtered to real item shapes so `27 3/8"` cannot
masquerade as one), plus `rules/defs/fab.yaml` — FAB-JOB-POPULATED,
FAB-DWGNO-POPULATED, FAB-PAGE-CALLOUT, FAB-ITEM-UNIQUE. `8601-141F` now returns
**PASS with 7 rules run and 0 skipped**, so `expected/8601-141F REV 1.json` goes
back to PASS — earned this time, not granted.
- **FAB-ITEM-UNIQUE checks DUPLICATES ONLY, and that is deliberate.** The obvious
  companion "no gaps" check would be WRONG: 141F is clean ground truth and it
  skips CF.08, CF.11, CG.08, CG.17, CG.18, EA2.02, EA2.11, LS.09, LS.10. Gaps are
  ordinary in FAB numbering. Adding a gap check would have manufactured false
  accusations on a good drawing — the exact failure being fixed in item 4 above.
  **The data said no; I did not add the rule I expected to add.**
- A FAB set's last page is an empty continuation page (headers, no rows). Holding
  it to "item numbers must be readable" was a false alarm, so the penalty applies
  only to a page carrying a real BOM (`_FAB_MIN_BOM_ROWS = 5`). Its title-block
  and page-callout rules still run, so the page is not unchecked.

**8. New sheet types the corpus never had: CF, JB3, A1, and bare A.** The suffix
parser handled them already (`[JOB#]-XXX-Y[Y[Y]]`); what did not was
`_MAIN_SUFFIXES`, used as the template fallback for pages with no text at all. An
unlisted suffix classifies UNKNOWN, which is safe (NEEDS_REVIEW either way) but
skips the main title-block rules. **Add new suffixes here as they appear** — or
decide, with Sam, whether "anything that is not F is the main template" is a safe
universal rule.

**Corpus now: 4/4 drawings, recall 1/1, 0 false positives** — the first time the
known errors have ever been detected. The red-rectangle markup path, listed above
as "unexercised — do not trust", is now exercised: three real `Square` annotations
on a real drawing, visually confirmed to land on the right text.

### Independent verification of the production-run fixes (2026-08-03, round 2)

The verifier confirmed the headline claims — corpus 4/4, recall 1/1, 0 false
positives; all 66 reconciliations balanced; each of the four FAB rules proven to
go RED by mutating the real 141F PDF (not a fixture) — and then found four things
worth acting on.

**The hollow pass had MOVED, not died.** `IC-BOM-ITEM-SEQ` still returned an
affirmative PASS on all six FAB pages having examined ZERO rows (FAB item numbers
are alphanumeric, so `row_no` is never set and the row filter empties the list),
and the run summary listed it under **"Rules run (7)"** with "Checks NOT PERFORMED
(none)". Same failure as the original hollow PASS, relocated from the sheet level
to the rule level, and my fix set had walked straight past it.
Fix is structural, not a scoping tweak: `PrimitiveResult.examined` /
`CheckOutcome.examined` record how much a rule actually LOOKED AT. A PASS that
examined nothing is now pulled out of "Rules run" into its own summary section,
"Rules that had NOTHING TO EXAMINE on these drawings ... do not read them as
coverage". **The general lesson: `skipped_reason` could only see rules the ENGINE
declined to run. It could not see a rule that ran and inspected nothing. Coverage
has to be measured, not inferred.**

**A real false-positive class in the new contamination scan.** The bare-token path
keys on the job number's leading digit, so for job 8601 ANY 8000-8999 token
qualifies. Square D / Schneider **Class 8501** (relay), **8536** (contactor) and
**8903** (lighting contactor) are everyday designations on industrial electrical
drawings — precisely what CAPE ELECTRIC would print. `3003` is safe against job
8601 only by luck (wrong leading digit); it would fire on a 3xxx job.
Fix: context. A catalog word BEFORE the token (`CLASS`, `TYPE`, `CAT`, `SERIES`,
`MODEL`, `NEMA`, ...) or a unit AFTER it (`HRS`, `LBS`, `A`, `AWG`, `MCM`, ...)
means it is not a job number. This applies ONLY to the weak bare-token path —
a drawing number and a CAL tag are unambiguous job positions and are never
suppressed. That required scanning OCR **lines** rather than words, because
tesseract emits one span per word and "CLASS" and "8536" arrive separately;
`_OffsetCells` maps the match offset back to the word that carries the code so
the red box stays tight on the number. 11 catalog/measurement cases excluded,
all 6 real contamination cases still caught, corpus still 4/4 recall 1/1.

**The stamp missed a clean spot by TWO POINTS and printed over the drawing.**
`8601-141F` has **3410** collision-free footprints; the roomiest sits 13pt from
the page edge, and `EDGE_MARGIN` is 15. Every one was rejected and the stamp went
down through `*CAL8601N141*` with a "check by hand" warning. `EDGE_MARGIN` is OUR
preference; "place only where it fits without colliding" is Sam's non-negotiable —
the preference has to yield. Added a relaxed pass down to `EDGE_MARGIN_MIN = 8`
(a floor, below which a printer may clip) before the least-collision fallback.
141F now stamps clear in the top-right corner and ships no warning. **The
long-standing "141F ships with a stamp cutting through *CAL8601N141*" entry is
resolved.**

**`docs/RULES.md` had gone stale** — still marking TB-DWGNO-FORMAT,
IC-SHEET-COUNT and IC-BOM-ITEM-SEQ as "planned, not yet implemented" while they
were shipping and producing findings. Someone decides what AutoCheck covers by
reading that file. Corrected, and drift is now a TEST: every rule `load_rules()`
returns must appear in the doc marked implemented.

**The corpus harness could not have caught the trap it exists to guard.** It only
diffed findings against `expected/*.json`, so an unreadable sheet reading clean
would surface only if the expectation file happened to disagree — and an
expectation file is data that can itself be wrong. `verify.vector_trap_violations()`
now derives the invariant from the report: a non-native-text page, or an UNKNOWN
template, that reports PASS fails the drawing outright.

**Raised and NOT acted on, deliberately:** the FAB form has a `Customer:` field
and no rule checks it. It is printed only on the LAST page of a set (confirmed:
pages 1-5 of 141F contain no "Customer" string at all), so a per-page rule would
raise five false NEEDS_REVIEW per document — 65 across a job like 8601. Doing it
properly needs a document-level check, and whether a blank customer on a fab BOM
is even an error is Sam's call, not mine to invent. **Ask before building.**

## The Windows self-replacement was broken (Sam, 2026-08-03) — the "still unproven" path

Reported from the shop PC: **"the updater seems to install the update, but does
not re-open the app, and when manually re-opened the previous version persists."**
This is exactly the path recorded above as *"Still unproven: ... the Windows
self-replacement (detached helper waits for the PID, swaps, relaunches)."* It had
never run, and it did not work. **An unproven path is a broken path until a real
machine says otherwise.**

FIVE defects in `_windows_swap_script`, each sufficient on its own:

1. **CRLF became CRCRLF — the prime suspect.** `Path.write_text()` uses text mode
   with `newline=None`, which translates every `\n` to `os.linesep`. On Windows
   that turns the `\r\n` in the script into `\r\r\n`; cmd then reads the label as
   `wait\r`, every `goto` fails, and the helper dies silently. **Invisible on
   Linux, where `os.linesep` is `\n`** — the same shape as the cp1252 mojibake
   and the two packaging bugs before it. Fixed with an explicit
   `open(..., newline="")` helper.
2. **It waited on the WRONG PROCESS.** `os.getpid()` in a PyInstaller ONEFILE
   build is the CHILD: the bootloader extracts the payload and runs the app as a
   child while the PARENT keeps the .exe open. The helper saw the child exit and
   then tried to replace a file the parent still held.
3. **It tried to OVERWRITE a held file.** Windows forbids that — but it PERMITS
   RENAMING a running executable. The swap now moves the old exe aside first and
   drops the new one into the freed name, which removes the race instead of
   trying to win it. The PID wait is now only cosmetic (avoid two windows) and is
   bounded, so it can never hang the swap.
4. **Every failure was silent.** `>nul` swallowed the output and no errorlevel was
   checked, so a failed move fell through to `start` and relaunched the OLD
   binary. Now every step is logged to `%TEMP%\AutoCheck-update.log`, both moves
   are error-checked, and a failed second move ROLLS BACK.
5. **`timeout /t 1` needs a console.** Launched DETACHED there is none, so it
   failed instantly and the wait spun hot. `ping -n 2 127.0.0.1` waits without one.

Also removed the mid-script `del "%~f0"`: cmd reads a batch file line by line and
deleting it before the last line can make the next read fail. A stale 2 KB file
in TEMP is a far better trade, and the log beside it is worth keeping.

**The worst part was not the swap failing — it was AutoCheck SAYING IT HAD
UPDATED.** A QC tool whose whole value is that its word means something cannot
report a success it did not achieve. `mark_pending_update()` now records the build
being installed BEFORE handing over to the helper, and `check_pending_update()`
runs on the next start: if the running build id is not the one promised, the user
is told plainly, once, with the log path. The dialog no longer promises a restart
it cannot guarantee either.

**Test lesson repeated:** the batch cannot be executed on Linux, so the tests
assert the DECISION and the STRUCTURE, not the shell — rename-before-overwrite,
errorlevel checks present, rollback path present, log written, no console-only
`timeout`, bounded wait, and the raw bytes contain zero `\r\r\n`. Each of the six
was verified to FAIL against the original script text before being committed.

## SECOND PRODUCTION RUN (Sam, same 61 drawings, 2026-08-03)

| | first run | second run |
|---|---|---|
| clean (PASS) | 35 | **45** |
| FAIL | 2 (one of them FALSE) | **3 (all real contamination)** |
| NEEDS_REVIEW | 24 | **13** |
| files lost | 1 | **0** |

**Confirmed fixed ON THE REAL WINDOWS BOX**, not just on Linux: the cp1252
mojibake (every markup now reads `TITLE BLOCK — ...` with a real em dash), the
false "item 1 missing" on `8601-011-CF`, the `8601-131-JB3` FAIL, the lost file,
and the note icons covering the text they flag. `8601-205-I` produced **three
real `Square` annotations** landing exactly on the wrong "8600" — drawing number,
PROJECT NUMBER, and the CAL tag.

**The contamination scan found TWO MORE drawings** the previous run missed:
`8601-202-I` and `8601-206-I`. Both vector-only, both previously reported clean
by the older chat agent. NOT yet independently confirmed as true positives —
Sam has not sent those two files. **Ask for them before claiming a 3/3 result.**

**Remaining defect, found by reading the run summary rather than the totals:**
six FAB documents still reported page 5 as NEEDS_REVIEW. That page carries NO
bill of material at all — it is the approval block — but the extractor scraped
`THE CALVERT COMPANY`, `Drawn By: E3`, `Approved By: TWR` and the company address
as six BOM rows, which cleared the `_FAB_MIN_BOM_ROWS = 5` raw-count threshold and
tripped the "item numbers not readable" penalty on a good page.
Two fixes, because the raw row count was the wrong measure in the first place:
`_is_fab_footer()` stops the row scan at the signature block, and the penalty now
counts rows that LOOK like BOM rows (they carry a part number) instead of raw
rows. 021F page 5 goes from confidence 0.5 with 6 junk rows to confidence 1.0
with 0 rows.

**A reporting bug that understated coverage in the direction that matters.**
`ran -= set(skipped)` removed a rule from "Rules run" if it was skipped ANYWHERE.
On a 61-drawing job one unreadable sheet is enough, so `CONTAM-JOB` — which
caught three real drawings — was listed ONLY under "checks NOT PERFORMED". A
reader would conclude contamination had not been checked, the exact opposite of
the truth. Both sections now carry per-rule SHEET COUNTS:
`+ CONTAM-JOB (on 15 sheets)` alongside
`! CONTAM-JOB on 6 sheets (sheet not confidently readable)`.

### The update log from the shop PC — round 2 (Sam, 2026-08-03)

The log arrived and it was decisive, precisely because it stopped where it did:

```
AutoCheck update helper Mon 08/03/2026 13:33:42.70
  new    = C:\Users\E3051350\AppData\Local\Temp\autocheck-update-743jm7xp\AutoCheck.exe
  target = C:\Users\E3051350\OneDrive - nVent Management Company\Desktop\AutoCheck.exe
```

Three header lines and NOTHING ELSE. The very next statement was the
`tasklist` poll. **`tasklist` can block indefinitely on a locked-down corporate
machine** (AV/EDR hooks intercept process enumeration), and when it does the
helper sits there forever while the app has already told the user the update was
installed. Every other explanation predicts at least one more log line.

Fix: **the process poll is gone entirely.** It was only ever cosmetic — renaming
a RUNNING exe is allowed, so the swap never needed the app to have exited. A
fixed `ping -n 4` pause replaces it. **Anything optional that can hang has to
go.** Every step now logs before it acts, so the next log says exactly where it
stopped rather than only that it started.

**The second thing the log revealed is environmental and would have cost hours
to guess: the exe runs from a OneDrive-synced Desktop.** A synced folder is
hostile to swapping a 130 MB executable — OneDrive can hold the file open while
it uploads, Files On-Demand can turn it into a placeholder, and every swap
re-uploads the whole binary. `running_location_advice()` now detects OneDrive
(and UNC paths) and names it as the likely cause instead of offering generic
"could not be replaced" advice; the README says to keep AutoCheck.exe in a plain
local folder such as `C:\AutoCheck`.

**Lesson about the diagnostics themselves:** the previous round's fix added the
log, and the log is the only reason this was solvable at all. It converted "the
updater does not work" into "it stops at line four". Logging every step BEFORE
acting, not after, is what made the gap visible.

### The .cmd helper is GONE — the swap is done in-process (Sam, 2026-08-03, round 3)

Second log, same shape, same three lines and nothing more:

```
AutoCheck update helper Mon 08/03/2026 16:06:06.19
  new    = ...\Temp\autocheck-update-qp2n2rfq\AutoCheck.exe
  target = ...\OneDrive - nVent Management Company\Desktop\AutoCheck.exe
```

Sam was on build `10.e105d3b` (the first swap rewrite, which still polled
`tasklist`) trying to install `12.955fbe1` (the build where the poll is gone), so
this failure is *consistent* with the tasklist diagnosis — but that is the second
time this helper has failed in the field and left nothing to debug beyond "it
started". **A component that can only be diagnosed by shipping another build to
the person having the problem is the wrong design.**

**The batch file is deleted. The swap now happens in Python, in-process,
before the app exits.** Everything the helper did is done directly:
`os.replace(target, target + ".old")` then `shutil.move(new, target)`. The
Windows rule that makes it possible is the same one the helper relied on — a
running .exe cannot be OVERWRITTEN but CAN be RENAMED — except now a failure is
an exception with a message instead of a silent batch, and there is no dependence
on cmd being allowed to run a script out of TEMP, on `tasklist` returning, or on
a console existing.

- **Relaunch is deferred** to `finish_update()`, called after `root.mainloop()`
  returns, so the new copy starts only once the window has closed. Swapping
  in-process would otherwise put two AutoCheck windows on screen at once.
- **Rollback is tested**: if the new file cannot be moved into place, the old one
  is put back. Leaving no executable at all is the worst possible outcome.
- `cleanup_old_binary()` removes the `.old` file on the next start.
- `log_step()` writes every step to the same `%TEMP%\AutoCheck-update.log`.

**Test-hazard lesson, found the hard way:** faking Windows with
`monkeypatch.setattr(os, "name", "nt")` **breaks pathlib for the rest of the
session** — it reads that same attribute to choose its Path flavour, and every
later `Path()` raises `NotImplementedError: cannot instantiate 'WindowsPath'`.
The platform check is now `_is_windows()`, a function tests can patch safely.

**The pending-update warning WORKED** — Sam's screenshot shows AutoCheck telling
him plainly that it tried to install 1.0.0 build 12.955fbe1 and is still running
10.e105d3b. That is the safety net doing exactly its job: the tool did not claim
a success it had not achieved.

### A failed swap must hand the user the file, not just an apology (2026-08-03)

Sam, reasonably: *"I can't verify the latest version of AutoCheck if I can't
obtain it."* Every fix so far has only taken effect in the build AFTER a manual
download, because **the code that performs an update is the code already
running, not the code being installed**. That is inherent, but being stranded
afterwards is not.

`stage_beside_current()`: when the swap fails, the verified download is copied
next to the current program as `AutoCheck-new.exe` (falling back to the Desktop,
then the home folder), the window says exactly which file to rename, and the
folder is opened. Replacing it becomes a rename instead of another 130 MB
download over a shop connection. The current version keeps working until they do.

**Test hygiene lesson:** the first version of these tests used a literal
`/nonexistent-root/...` path to simulate an unwritable folder. An earlier test
in the same file called `mark_pending_update`, which does
`mkdir(parents=True, exist_ok=True)` — running as root that CREATED
`/nonexistent-root`, and the staging tests then "passed" by writing to it. Tests
must not touch anything outside `tmp_path`; an unwritable location is now
simulated with a FILE (nothing can be created beneath one), which needs no
privileges and cannot leak.

## THIRD PRODUCTION RUN — and the first confirmed NEW catch (Sam, 2026-08-04)

Build 13 running. Same 61 drawings.

| | run 1 | run 2 | run 3 |
|---|---|---|---|
| clean (PASS) | 35 | 45 | **51** |
| FAIL | 2 (one FALSE) | 3 | **3 (all real)** |
| NEEDS_REVIEW | 24 | 13 | **7** |
| files lost | 1 | 0 | **0** |

The 7 NEEDS_REVIEW are now EXACTLY the ten vector-only sheets minus the three
that failed — i.e. every remaining review is a sheet whose text is drawn as line
geometry. That is the correct floor: those cannot be affirmatively verified and a
human must look. **Every FAB page now passes**, which was 13 documents / ~77
sheets of "not checked" two runs ago.

**`8601-202-I` CONFIRMED as a true positive, and it is a new class of error.**
The sheet reads:
`MATERIAL # 8602-011,021,031,041,051,061,071,081,131,141,151,161,171,181`
Those fourteen run numbers are exactly job 8601's own drawing set (011F, 021F,
031F, 041F, 051F, 061F, 071F, 081F, 131F, 141F, 151F, 161F, 171F, 181F all exist
in this job), so the prefix should read **8601**. Two things make this
significant: it is a wrong job in the BODY of a drawing rather than the title
block, so it is only reachable through the fallback identity scan; and 8602 is a
*near-miss* of 8601, exactly the shape a human proof-reader skims past.
Added to the corpus as a second known_bad. `8601-200-I` (clean, vector-only,
same family) is added alongside it as the false-positive guard.
**Corpus: 6 drawings, recall 2/2, 0 false positives.**

**A real defect found by re-checking an output: AutoCheck flagged its own report
page.** The appended findings summary QUOTES the findings, wrong job numbers and
all. On a re-check of `202-I`'s output that turned one real error into three —
two phantoms of the first. Anyone who re-runs a results folder would have seen
it. `summary_page.SUMMARY_MARKER` is now printed on the page and matched in
`extract_sheet`, which flags `Sheet.is_report_page` and returns immediately;
`evaluate_document` drops those pages entirely, so they are neither checked nor
counted in the page total that `SHEET x OF y` is judged against.

**Diagnostic lesson, twice in one session:** twice now a "behaviour change" was
actually my own renamed test file. `parse_sheet_type` reads the FILENAME, so
`202-I.pdf` classifies UNKNOWN where `8601-202-I REV 1 SHT 1 OF 1.pdf`
classifies MAIN — different template, different applicable rules, different
counts. **Always reproduce with the original filename** before concluding
anything about behaviour.

### Windows CI caught a real OCR bug the Linux corpus could not (2026-08-04)

Sam: *"Not seeing a new version when I launch AutoCheck."* The published build was
`14.e161133` and CI run **#15 had FAILED**, so the 202-I work never shipped. The
failing step was the test suite, not the build, and the failure was real:

```
assert report.b_count == 1, "the one real error, and only that"
E   assert 0 == 1
```

**`8601-202-I` returned b_count 1 on Linux and 0 on Windows.** Cause: the corpus
fixture is an AutoCheck OUTPUT, so it carries a red box annotation — and that box
is drawn EXACTLY on top of the text it flags. `page.get_pixmap()` renders
annotations by DEFAULT, so OCR was reading the wrong job number **through its own
highlight**. Linux tesseract coped; the Windows build did not.

Fix: `get_pixmap(..., annots=False)`. OCR must read the DRAWING, never our own
markup. This is not OCR tuning — it is removing our markup from the input. It
also makes re-checking a marked-up copy behave sanely, which is a thing a user
can plausibly do.

**Two lessons.** First, **a fixture that is also an output can hide a defect
behind the tool's own drawing** — the red box helped a human read the sheet and
stopped the machine reading it. Second, and more useful: **the cross-platform CI
was the only thing that could have found this.** The Linux corpus was green, and
would have stayed green, while the shipped Windows product missed a real error on
a drawing it had itself flagged the day before.

### Windows CI ran the suite with NO OCR for sixteen builds (2026-08-04)

**I misdiagnosed this once and shipped the wrong explanation, so the correction
comes first.** The entry above ("Windows CI caught a real OCR bug the Linux
corpus could not") blames run #15 on tesseract failing to read the wrong job
number *through AutoCheck's own red box*. That was wrong. Left in place per the
append-only rule, but do not trust its causal claim.

Run #16 failed too, and its second assertion said it plainly:

```
assert '8602' in ''
```

An EMPTY string. OCR had not misread anything — it had returned **zero tokens**.
`ocr_page` was producing nothing at all in the pytest step.

**Cause: `choco install tesseract` cannot change the PATH of a step that is
already running, and the next step inherits the runner PROCESS environment, not
the registry.** The workflow recorded the install directory in
`AUTOCHECK_BUNDLE_TESSERACT` so PyInstaller could EMBED it — which is why the
built exe's self-test has always exercised OCR correctly (run #16's self-test
reports `ERRORS FOUND 8601-202-I (errors=1)`, i.e. the product is fine on
Windows). Only `GITHUB_PATH` carries a PATH change forward, and nothing wrote to
it. So **the product worked and its verification was hollow.**

**Why sixteen green builds hid it.** `_run` swallows every exception and returns
`[]`, and an empty span list is indistinguishable from "this page is blank".
Tests asserting an error is FOUND fail loudly — but there were none that
depended on OCR until 051f535. Every test asserting a clean sheet STAYS clean
passed happily having examined nothing. Roughly a fifth of a real job is
vector-only, so the vector-text trap — the defense this whole tool exists for —
had never once been exercised on the platform we ship.

Fixes, in order of importance:
- **`tests/conftest.py` refuses to run the suite at all when OCR is
  unreachable**, via `pytest_collection_modifyitems` raising `UsageError`. A
  green run without OCR is a lie about the only thing that matters here. Proven
  to go red before committing (`no tests ran` + the message).
- `ocr_available()` answers "can we OCR at all?" separately from "what did OCR
  find?". The workflow now calls it as its own step BEFORE pytest, so a missing
  engine reads as a missing engine rather than as a puzzling assertion failure
  inside a drawing test.
- **In the product**, a missing engine used to be reported to the user as
  `OCR produced no tokens` — a statement about the DRAWING. It now says
  `OCR engine unavailable (...) - this sheet was NOT read`. Confidence stays
  0.1 / NEEDS_REVIEW either way, so nothing could ever have passed falsely; the
  bug was in what the user was told, not in the verdict.
- `echo "$dir" >> $env:GITHUB_PATH` in the workflow — the actual root cause.
- CI `paths:` did not include `tests/**` or `corpus/**`, so **a change to a
  regression test could not re-run the regression.** Added.

**The `annots=False` change from the previous entry stays.** Re-checking an
already-marked-up copy genuinely must read the drawing rather than our own
annotations. It is right on its own terms — it simply did not cause and did not
fix run #15. The test that guards it now records that distinction rather than
the story I first told about it.

**Lesson, and it is the same one this file keeps recording in new clothes:** a
verification step that cannot fail is worse than none. This time it was subtler
than usual — the step COULD fail, and did, but only for the one assertion that
happened to require OCR to succeed. Everything else in the suite degraded to
vacuous silently. **Ask what a check does when its INPUT is missing, not only
what it does when the code is wrong.**

**Second lesson, about me:** I had the failing log in front of me and read the
first failure (`assert 0 == 1`) as confirmation of a theory I already liked,
without reading the second (`assert '8602' in ''`) which contradicted it. The
empty string was the whole answer and it was on screen the entire time.

## Addressing the update issue, with build 17 live (2026-08-05)

**CI run #17 is GREEN and `17.db705cc` is published** — verified against the live
manifest, not assumed: `curl` of the shipping `latest.json` returns build_id
`17.db705cc`, sha256 `96f1ffbe…`, 135.9 MB. Sam is on `14.e161133`, so the
banner will offer it. Builds 15 and 16 never existed as artifacts, which is the
whole of "not seeing a new version".

Build 14 already contains BOTH the in-process swap (13) and the
`stage_beside_current` fallback (14), and **neither has ever run on Sam's
machine** — every field failure so far predates them or was build 10 trying to
install 12. So 14 → 17 is the first genuine test of the rewritten updater.
Rather than wait for it, three defects were found by reading the path end to end:

**1. The folder warning was purely REACTIVE.** `running_location_advice()` was
only ever reached from `check_pending_update()` — i.e. after an update had
already failed, after a 130 MB download over a shop connection. AutoCheck knows
`sys.executable` is on a OneDrive path the moment it starts, and moving the file
takes ten seconds. Split into `hostile_location()` (the predicate) +
`location_warning()` (forward-looking, shown in the update banner beside the
"Update now" button) + the existing post-failure advice. **`location_warning()`
returns "" for an ordinary local folder** — a warning that always fires is one
nobody reads, which is the lesson the PARTIAL banner already taught.

**2. A staged update sent the user back for another download.** When the swap
fails, the verified binary is parked beside the exe as `AutoCheck-new.exe` and
the user is told to rename it. But `mark_pending_update()` had already been
written WITHOUT that fact, so the next start said "Downloading AutoCheck.exe
again by hand always works" — advice that is both wrong and expensive when a
checked copy is sitting right there. The marker now carries `staged`, and the
next-start message names the file and the rename. It falls back to the old text
if the staged file has since gone.

**3. A failed ROLLBACK was reported as a generic failure.** `_swap_in_place`
moves the running exe aside, then moves the new one in; on failure it rolls
back. If that rollback ALSO fails there is **no AutoCheck.exe at all** — the one
outcome that leaves the shop with no tool. It raised the bare `OSError`. It now
raises a message naming the exact `.old` file and what to rename it back to.

All three were verified to go red against the previous code before committing
(7 of the 9 new tests fail on the old source; the other two are deliberate
regression guards on behaviour that must NOT change).

**Still unproven, and it stays unproven until a real machine says otherwise:**
the in-process swap itself. The honest position is the one this file has already
recorded once — *an unproven path is a broken path until a real machine says
otherwise*. What is different now is that all three failure exits are
informative: swap works, or the file is handed over with a rename instruction,
or the user is told exactly which file restores their working copy.

### Independent verification of the update work (2026-08-05) — one real gap

The verifier confirmed every claim and matched the numbers exactly: the conftest
OCR guard blocks the suite (proven by moving `/usr/bin/tesseract` aside — 0 tests
run, exit 4); `extract_sheet` on 205-I with no engine gives confidence 0.1 and
**all 11 rule outcomes NEEDS_REVIEW, none PASS**; 7 of the 9 new updater tests
fail against the parent commit, as claimed; 134 passed / 1 skipped; corpus 6/6,
recall 2/2, 0 false positives. It also noted that `_sheet_needs_review()` gates
on `text_layer is not NATIVE_TEXT` independently of confidence, so such a sheet
cannot reach PASS by any route — a stronger guarantee than I had claimed.

**The gap it found, and it is the worst outcome the updater has: nothing stopped
the user closing the window MID-SWAP.** `_swap_in_place` renames the running exe
aside and then moves the new one into its name; between those two steps there is
no `AutoCheck.exe`. The swap runs on a daemon thread and there was no
`WM_DELETE_WINDOW` handler at all, so the OS close button destroyed the window
unconditionally — killing the process in that gap leaves **no working copy, and
not even the rollback runs, because there is no exception to catch.** Every other
failure path had been made informative; this one had no path at all.

- `AutoCheckApp.on_close()` now refuses to close while `_swapping`, explaining
  why. The flag is set around `apply_update` ONLY and cleared in a `finally`, so
  a failed swap cannot lock the window shut forever.
- Downloading is deliberately different: nothing has been touched yet, so the
  user may abandon it after confirming. Guarding the whole worker would have
  blocked closing during a 130 MB download.
- `root.protocol("WM_DELETE_WINDOW", app.on_close)` in `main()` — without it the
  method is dead code.

**Test-platform note:** this dev container has no Tk, so the behavioural tests
`importorskip` here and run on the Windows CI runner (the platform the guard
protects). Because a test that only runs elsewhere is a test I cannot prove goes
red, they are backed by AST-based STRUCTURAL tests that run everywhere: the
close button is intercepted, `_swapping` is cleared in a `finally`, and the flag
brackets `apply_update` but not `download_update`. All four runnable new tests
were verified red against the parent commit.

**Also fixed (verifier, minor):** `download_update` created a fresh ~130 MB temp
folder per attempt and nothing ever removed them. That bites precisely in the
case this release exists to prevent — a user retrying a failing swap from a
OneDrive folder quietly loses a gigabyte. Previous `autocheck-update-*` folders
are now cleared, our prefix only, and never when a caller passes its own dir.

**Pinned as deliberately-fine rather than accidentally-fine** (verifier raised
it, no change needed): retrying after a catastrophic double failure hits
`FileNotFoundError` inside the swap, which `_update_worker` catches and routes to
`stage_beside_current`. It degrades to the hand-over path; there is now a test
saying so on purpose.

## FOURTH PRODUCTION RUN — the HYBRID sheet (Sam, 2026-08-05)

Same 61 drawings, same headline as run 3 (51 clean / 3 FAIL / 7 NEEDS_REVIEW,
0 files lost). Sam sent four outputs. The totals said nothing new; one of the
four drawings did.

**`8601-151-A1` carries 4717 characters of REAL NATIVE TEXT — a complete,
legible title block — and AutoCheck marked it up five times with "Could not
locate the CUST field. Verify it by hand."** The field plainly reads CAPE
ELECTRIC. PROJECT NUMBER, SCALE, the drawing number and the P.O. are all there
in the text layer. Six amber notes on a sheet whose title block is perfectly
readable.

This is the **hybrid export** the vector-trap entry predicted: TrueType title
block as real text, SHX body as line geometry (24421 vector objects on a
2448x1584 sheet). The 6x6 coverage metric classifies it `vector_only`, and
**that is CORRECT and must not change** — the body cannot be verified, so the
sheet is NEEDS_REVIEW. What was wrong was the CONCLUSION drawn from it:
`extract_sheet`'s non-native branch threw the native text away
(`sheet.text_spans = ocr_page(page)`) and never called `extract_titleblock` at
all. **"Geometry dominates this page" is not "the title block is unreadable."**

Fix: on a non-native sheet with a recognized template and real text, read the
title block (and BOM) from the drawing's own text. 151-A1 goes from **6 findings
to 1** — the honest "no usable text layer, verify by hand" — and stays
NEEDS_REVIEW. The engine gate (`_sheet_needs_review` keys on `text_layer`) means
no amount of readable title block can turn such a sheet into a PASS.

**The trap in the fix, which nearly cost more than it gained.** The fallback
identity scan ran only `if not identity_was_readable`. Populating the title
block would therefore have SWITCHED THE BODY SCAN OFF on exactly these sheets —
trading the noise fix for losing `8601-202-I`'s `MATERIAL # 8602-011,...`, which
lives in the body, not the title block. The condition is now
`not identity_was_readable OR the text layer is not native`: on a hybrid export
a readable title block says NOTHING about the rest of the page. Duplicate hits
between the two paths were already handled by `_emit`'s (code, 4pt-position)
de-duplication. Pinned by
`test_a_readable_title_block_does_not_switch_off_the_body_scan`.

**Both directions are tested, because the opposite mistake is just as bad.**
`8601-200-I` has 70 native chars — that is AutoCheck's OWN STAMP and nothing
else. Its five "could not locate" notes are HONEST and must remain. A test
asserts a genuinely unreadable sheet still says so, so the noise fix cannot
quietly become a false reassurance.

`8601-151-A1` is now in the corpus as the hybrid fixture it never had:
**7 drawings, recall 2/2, 0 false positives.** The two tests asserting the fix
were verified red against the previous source; the other four are guards on
behaviour that must NOT change (still vector_only, still not clean, unreadable
sheets still say so, body scan still catches 202-I).

**Measured, not assumed:** of the four sheets sent, only 151-A1 is hybrid. The
`-I` sheets carry 70 native chars each (our stamp), and `8601-131-CF` is genuine
native text at 2830 chars and reads clean with 9 title-block fields — the sheet
type that produced the false "item 1 missing" in run 1.

**Still outstanding:** `8601-206-I`, the third FAIL, has never been sent and
remains the one unverified catch. Do not claim 3/3 recall without it.

**Noted, not fixed (cosmetic, Sam's call):** the appended summary page renders
em dashes as `·` — base-14 `helv` substituting the glyph in `insert_text`. This
is NOT the cp1252 mojibake from run 1: the red markups on the drawing itself
carry a proper em dash, and the page is legible. Flagged rather than changed.

## The update that could not START (Sam, 2026-08-07) — and the bootstrap trap

Sam moved `AutoCheck.exe` off the OneDrive Desktop to a plain `C:\` folder (the
thing the previous entry asked for) and the update still failed — but in a NEW
way. Two dialogs:

```
Failed to execute script 'launcher' due to unhandled exception:
No module named 'pydantic_core._pydantic_core'
...
Warning: Failed to remove temporary directory:
C:\Users\E3051350\AppData\Local\Temp\_MEI176362
```

**I suspected my own packaging change first and was WRONG — say so plainly.**
Build 17 was the first build after I added Tesseract's directory to
`GITHUB_PATH` (so pytest could find it, per the entry above). PyInstaller walks
`PATH` hunting dependent DLLs, so a plausible story was that Tesseract's DLLs
had been pulled in and collided with something. Checked instead of theorised:
downloaded the published binary and read its archive.
`pydantic_core\_pydantic_core.cp312-win_amd64.pyd` **is present**, along with
fitz, tesseract.exe, `_tkinter`, libtesseract and `rules\defs`, and there are
ZERO stray Tesseract DLLs at the bundle root. The build is sound and the
`GITHUB_PATH` change is exonerated.

**So the module was IN the file and absent when Python imported it — a failure
AFTER extraction.** A onefile executable unpacks its whole ~130 MB payload into
`%TEMP%` on every start. That extraction does not fail cleanly when it runs out
of room: it leaves files missing and Python reports whichever module it happened
to lose. The name in the error is arbitrary; the cause is the drive. The failure
to remove `_MEI176362` is the corroborating symptom.

**Why Sam's %TEMP% would be unusually full is our own doing, and it is a
bootstrap trap.** Every failed update attempt over the previous week left a
~130 MB folder behind. `_clear_old_downloads()` fixes that — and it landed in
build 18, which he cannot install because of the very problem it fixes. Same
structural point already recorded once: *the code that performs an update is the
code already running, not the code being installed.* Antivirus stripping a Rust
`.pyd` out of the extraction folder is the other candidate that fits the same
evidence; both are checkable by the user in about a minute.

Fixes (neither helps Sam's CURRENT copy — that is the trap — but both stop it
recurring):
- **`_check_room_for()` refuses a download the machine has no room to finish**,
  using the size CI has always published in `latest.json` but which `UpdateInfo`
  was silently dropping on the floor. It names the drive and the shortfall
  instead of failing incomprehensibly two steps later. An unknown size or a
  failed probe never blocks an update — absence of information is not a reason
  to refuse when the checksum and self-test still gate the install.
- **"could not start at all" is no longer reported as "failed its own
  self-test".** Different causes, different fixes: the old wording sent the user
  hunting for a bad build when the real problem was their disk or their AV. A
  genuinely broken build (runs, reports FAILED) is still called one — both
  directions are pinned by tests.

**The safety gate worked.** The update was REFUSED, not half-installed; build 14
was untouched and kept checking drawings. That is the design behaving correctly
under a failure nobody had anticipated.

**Test-fixture lesson:** `_publish()` in `tests/test_updater.py` did not write a
`size` field, so the new check would have been tested against a manifest shape
that never ships. The fixture now mirrors what CI actually publishes. A fixture
that drifts from the real artifact tests nothing.

## FIFTH PRODUCTION RUN — 8601-206-I CONFIRMED, recall 3/3 (Sam, 2026-08-07)

Sam sent the ENTIRE results folder (61 drawings, 122 files) rather than a
handful of PDFs. That is what finally closed the last open question, and it is
worth noting as process: **the findings JSON for every document, together,
answers questions no sample of four PDFs could.**

| | run 3 | run 4 | run 5 |
|---|---|---|---|
| clean (PASS) | 51 | 51 | **51** |
| FAIL | 3 | 3 | **3 (ALL THREE NOW CONFIRMED)** |
| NEEDS_REVIEW | 7 | 7 | **7** |

**`8601-206-I` is a TRUE POSITIVE — verified by reading the drawing, not by
trusting the tool.** It had been flagged in three successive whole-job runs and
never once checked. The title block was rendered at 6x and inspected:

```
CUSTOMER P.O. No.  S203726167        SCALE NTS   DWG SIZE A      8600-206-I
PROJECT NUMBER:                      DISCRETE JOB NUMBERS:
8600                                 CAL8600N011CG,021CG,031CG,041CG,051CG,061CG
```

The P.O. is job 8601's own, so the sheet unambiguously belongs to this job while
carrying job **8600** in three places: the drawing number, the PROJECT NUMBER
field, and the nVent CAL tag. Same error shape as 205-I, same three positions.
Vector-only, so all three are reachable ONLY through OCR — a text-layer search
returns nothing and the sheet would read clean.

**Recall on the production job is 3/3 drawings for the first time.** Added to
the corpus as the third known_bad: **8 drawings, recall 5/5, 0 false
positives.** (5/5, not 3/3: `verify` counts KNOWN ERRORS, and 206-I carries
three of them. That is the headline this file already insists on — recall over
known errors, never a pass-rate over drawings.)

**Zero false positives across 61 drawings.** 51 documents produced NO findings
at all. Every sheet carrying anything is either one of the 3 real FAILs or one
of the 7 vector-only sheets that cannot be affirmatively verified. That is the
correct floor, not a shortfall.

**The hybrid fix is confirmed IN THE FIELD, the same day it shipped.**
`8601-151-A1` reports **1 note in this run instead of 6**. The run summary shows
the other half of it: the `TB-*` rules now run on 46 sheets and appear under
"checks NOT PERFORMED" for 1 sheet, where before they ran on 47 and emitted five
false "Could not locate the CUST field" findings on a legible title block. The
tool got quieter AND more accurate at once. The six genuinely unreadable I-sheets
still carry 6 notes each, which is honest and must stay.

**The update issue appears RESOLVED**, inferred from the evidence rather than
reported: 151-A1 could only report 1 note on a build carrying the hybrid fix, so
Sam is no longer on 14. The `%TEMP%` exhaustion diagnosis is therefore the
likely one, and `_check_room_for()` should stop it recurring.

## Two business rules ANSWERED by Sam (2026-08-07) — both had been open for weeks

Both had been raised, deliberately left unbuilt, and recorded here as "ask
before building". Asking took one message and both answers changed the design.

### "The F suffixes denote a BOM. The rest of the documents should be drawings."

Sam's exact framing, and it is a better rule than the list being maintained.
`_MAIN_SUFFIXES` was a membership test of SEVEN suffixes. **Job 8601 alone
contains TWENTY-FOUR distinct suffixes and seventeen were unlisted**, covering
22 of the 61 documents:

```
listed:    A  A1  A5  CF  CG  I  JB3
unlisted:  AA EA EA1 EA2 EF GA JB1 JB2 JB4 JO1 JO2 JO3 JO4 NA1 NA2 NC
```

**Nothing had broken, and the reason matters:** a page with readable text never
reaches the suffix fallback — the template is read from the page's own content,
and all 22 classified `main` correctly that way. The list is consulted ONLY for
a page with no text at all. Every vector-only sheet in the job happened to be an
`I` or an `A1`, both listed. **We were covered by luck, not by design**; one `EA`
exported as geometry would have classified UNKNOWN and skipped the main
title-block rules (still NEEDS_REVIEW, so safe — but checked less).

Now: `F` -> FAB, anything else with a parseable drawing number -> MAIN. A file
whose drawing number cannot be parsed at all STAYS UNKNOWN — "not F means
drawing" must not promote a file we could not read, or the vector-text trap
loses a gate. `_KNOWN_SUFFIXES` survives purely for REPORTING
(`is_familiar_sheet_type`), because Sam noted the drawings vary by internal vs
customer print, sheet size and content: an unfamiliar type is worth surfacing
even though it is now checked like every other drawing.

### "The customer field should match the customer given to AutoCheck."

Built as **FAB-CUSTOMER-MATCHES**, and it required the engine's first
**document-scoped rule**. That was the whole reason for asking rather than
building: the FAB form prints `Customer:` ONCE PER SET, on the second-to-last
page. Measured across all fourteen fab documents of job 8601 — six-page sets
carry it on page 5, seven-page sets on page 6, and **no other page of any set
contains the string at all**. A per-page rule would have raised a false
NEEDS_REVIEW on every other page: ~70 across one job, which is precisely the
false-accusation failure recorded further up this file.

- `RuleDef.scope: page | document`. Document rules are evaluated once by
  `engine._evaluate_document_rules`, and the finding is attached to the page
  that actually carries it so the markup lands on the right sheet.
- Verified on the real fab documents: correct customer -> PASS; `ACME POWER` ->
  FAIL naming both values; no customer entered -> NEEDS_REVIEW, never PASS; the
  field missing from the whole set -> NEEDS_REVIEW ("a field we never found is a
  check we never performed"). Case and whitespace differences are not errors.

**THE HOLLOW PASS CAME BACK, THROUGH A NEW DOOR, AND MY OWN TEST CAUGHT IT.**
The first version let the PRIMITIVE decide "no applicable sheets" and return an
empty result — so on a MAIN-template drawing the fab rule recorded an
affirmative **PASS having examined zero sheets**. That is the third distinct
appearance of this failure (sheet level, then rule level via `examined`, now
scope level). Fixed structurally: applicability is decided in the ENGINE via
`RuleDef.applies_to_document_sheet`, exactly as it is for page-scoped rules, and
a rule that matches nothing records nothing. **A primitive must never be asked
whether it applies.**

`docs/RULES.md` updated (the drift test would have failed otherwise).
Full suite **182 passed / 4 skipped**; corpus **8/8, recall 5/5, 0 false
positives**.

## Build 24 on the real job — both new rules confirmed, and a DEAD-CODE promise

Sam ran the whole 61-drawing job on build 24, the first build carrying the two
rules he decided on.

**`FAB-CUSTOMER-MATCHES` returned 14 PASS — one per fab DOCUMENT, zero false
positives.** That is the number the document scope was built for: the per-page
version this file argued against would have produced ~70 amber notes on correct
drawings. Verdicts were otherwise unchanged (51 clean / 3 FAIL / 7
NEEDS_REVIEW, 51 documents with no findings at all), so two new rules cost no
new noise.

The suffix change had no visible effect, which is correct — every vector-only
sheet in job 8601 is still an `I` or `A1`. It is insurance against the sheet
that has not turned up yet, not a fix for a live symptom.

**`is_familiar_sheet_type()` shipped as DEAD CODE.** The entry above says an
unfamiliar type "is worth surfacing" and Sam was told it would be. Nothing in
the product ever called it — only its own test did. That is the SECOND time in
two days the same mistake shipped: `AutoCheckApp.on_close()` was written
without `root.protocol("WM_DELETE_WINDOW", ...)` wiring it to anything, and the
verifier caught that one. **A helper nobody calls is a promise nobody keeps**,
and a test that exercises the helper directly proves nothing about whether the
product reaches it. Now wired into the run summary, silent when every type is
known, and pinned by a test that fails against the dead-code version.

**Reporting-unit fix in the same pass:** the summary said
`FAB-CUSTOMER-MATCHES (on 14 sheets)`. It read 14 DOCUMENTS, not 14 of the 77
fab sheets. That section exists to make coverage honest, so `_unit()` now labels
a document-scoped rule in documents.

**Process note, recorded because it wasted real time twice today:** two heavy
pytest runs left competing for CPU produced a FAILURE that was pure contention —
a launcher self-test subprocess starved past its 300s timeout, reported as
`.....F`, and relayed to Sam as a confirmed failure before it was reproduced
alone. Run alone: 8 passed. **A red result is evidence about the code only once
the measurement is known to be sound.** Kill background runs before starting
another.

Full suite **186 passed / 4 skipped**; corpus **8/8, recall 5/5, 0 false
positives**.

### Build 25 is LIVE — confirmed against the shipping manifest (2026-08-17)

CI run **#25 green**, and the published `latest.json` at the fixed
`windows-latest-build` tag returns `build_id 25.c602389`, sha256 `50360e1b…`,
136.0 MB. That is the commit carrying the dead-code fix (unfamiliar sheet types
now reach the run summary) and the document/sheet reporting-unit correction, so
the next update Sam installs contains both.

Checked rather than assumed, per the entry above that had to correct a
"published" claim once already: runs #22-#25 are all green; the only recent
failure was #20, the hybrid fix pushed before the suite finished, fixed by #21.

## THE CANARY RUN — Sam audits the tool's coverage with deliberate nonsense (2026-08-19)

Sam ran the whole 61-drawing job on build 25 against a job context of **knowingly
wrong filler values** — job number `1337`, customer `TEST CUST` — so that every
field AutoCheck actually compares would light up and every field it ignores
would stay dark. All 61 documents came back FAIL, which is the canary working.
**Record the method: silence under a canary is proof a field is unchecked.** No
amount of green runs on correct drawings could have shown this; run 5's "zero
false positives across 61 drawings" and this run's finding are the same coverage
map read from opposite sides.

What fired: CONTAM-JOB (272 sheets — but only `job_number` and `drawing_number`
on readable sheets), TB-DWGNO-FORMAT (pattern derived from 1337), and
FAB-CUSTOMER-MATCHES (`CAPE ELECTRIC` vs `TEST CUST`, 14 documents). What stayed
dark while carrying values that contradicted the canaries:

1. **DISCRETE JOB NUMBERS** — Sam's headline ("Discrete job numbers were not
   checked"). Never extracted, never scanned. The `CAL8601N...` tags were only
   ever caught by the OCR fallback on vector-only sheets — the 9 "This tag
   reads" findings in the run are all on I/A1 sheets. On every readable sheet
   the field sat unexamined next to two fields being checked.
2. **CUST on drawing sheets** — POPULATED was checked; that it *matches* the
   customer was checked only on the FAB form.
3. **CUSTOMER P.O. No.** and **FOR** — compared against nothing, ever, and
   neither even had a POPULATED rule.

Asked directly, Sam decided all three: **the sheet's field must match the value
given to AutoCheck.** Measured before building: all 38 readable REV 2 sheets
extract all four values cleanly and every one matches the job values
character-for-character — so the match rules cost zero noise on a correct job
while catching every canary.

Built:
- `discrete_jobs` extracted on MAIN (label `DISCRETE JOB NUMBERS:`, value on the
  line below, like PROJECT NUMBER). **`value_below` clips to the label's
  x-column and the list is wider than its label**: measured on 8601-011-CG it
  kept 3 of 6 comma tokens. `_extend_row_right` continues the row while gaps
  stay under 12 pt (list tokens sit ~2 pt apart; the nearest unrelated cell is a
  30-60 pt gutter away). The truncation is pinned by a test.
- CONTAM-JOB scans the list token-by-token via `identity_tokens` — every CAL tag
  carries its own job code and each wrong one is its own error. A populated
  list no token can be read out of is NEEDS_REVIEW ("a check we did not
  perform"), same contract as the other identity fields. Overlap with the
  fallback scan on hybrid sheets is handled by `_emit`'s existing de-dup.
- `field_matches_context` primitive + TB-CUSTOMER-MATCHES / TB-PO-MATCHES /
  TB-PROJECT-MATCHES (extrinsic, main template, `_same_text` forgiving match).
  **The missing-field design had to dodge the hollow pass AND the noise trap at
  once**: FOR and CUSTOMER P.O. have no POPULATED rule, so a match rule silent
  on an absent field would let a readable sheet with the field missing pass
  clean (fourth appearance of the hollow pass, pre-empted this time). But a
  vector-only sheet already carries "verify by hand" notes, and three more
  per-field repeats is the 151-A1 noise lesson. The split: field absent while
  OTHER title-block fields were read off the page (bbox is the proof — sheet_of
  is filename-derived and does not count) → NEEDS_REVIEW naming the field;
  nothing read at all → return nothing and the engine's readability gate
  records the NEEDS_REVIEW skip. Both directions pinned by tests.

One canary artifact worth understanding, not fixing: job 1337 puts the
bare-token family scan into the 1xxx range, so a vector sheet's stray `1000`
was reported as a wrong job number. With a real 8xxx job the family scan has
measured clean (catalog/unit context words); a canary in a dimension-heavy
numeric family will always be noisier than a real job there.

Corpus: **8/8, recall 5/5, 0 false positives** — unchanged, now with three more
rules running on every readable MAIN sheet and one more field under CONTAM-JOB.
**Verification:** 12 of the 15 new tests fail against the parent source; the
three that pass either way are deliberate negative guards (correct values stay
silent, an unreadable sheet gains no extra notes, FAB documents untouched) —
vacuously green before the rules exist, which is their job. One existing test
adjusted: `test_contamination_flags_foreign_identity_fields` used a synthetic
sheet whose customer read "X" against ctx CAPE ELECTRIC — under the new rule
that is a genuine FOURTH error, so the fixture's customer now matches and the
test keeps measuring only what it names. Full suite **201 passed / 4 skipped**.

**A red-check that cannot go red, again in a new costume:** the first attempt
verified the new tests against the parent source in a `git worktree` — and got
15 GREEN, because `pip install -e .` resolves `import autocheck` through the
editable finder to the LIVE source no matter which directory pytest runs in.
The worktree was testing the fix against itself. Stashing the src changes in
place is the reliable way; the worktree method silently measures nothing.

## Sizing the BOM + geometry milestone — measurements and Sam's answers (2026-12-01)

Sam asked how feasible it is to grow AutoCheck into a BOM + geometry checker
across full jobs, partial jobs and single drawings. NOTHING is designed or
built yet. This entry records what was measured and what Sam said, because both
would be expensive to rediscover.

### The PDFs carry AutoCAD's LAYERS
**Every MAIN-template corpus PDF exports AutoCAD's layer table as PDF optional
content groups, and PyMuPDF attributes each vector path AND each text span to
its layer** (`get_drawings()[i]["layer"]`, `get_texttrace()[i]["layer"]`).
11-36 layers per sheet. The FAB form (`141F`) has none — it is not a CAD export.

Layer names seen: `Title Block`, `Border`, `TBORDER`, `Dimension`/`DIMENSION`/
`DIM`, `TEXT`/`Text`, `Hidden`/`GHIDDEN`, `Center`/`GCENTER`, `PHANTOM`,
`Equipment`, `Hardware`, `Conductor`, `Bus`, `Bar`, `Steel`, `Section View`,
`AM_5`/`AM_7`/`AM_CL`, and a `BOM ...` family: `BOM CUS`, `BOM DJN`, `BOM TTL`,
`BOM CAL`, `BOM DSC`, `BOM QTY`, `BOM REV`, `BOM SHT SIZE`. **Casing and
spelling vary between sheets** (`Dimension` vs `DIMENSION` vs `DIM`), so
anything built on this needs a normalising alias table and must treat an
unrecognised layer as unknown, not as absent.

1. **It holds on VECTOR-ONLY sheets.** On `8601-205-I` the stroked glyphs of the
   DISCRETE JOB NUMBERS field are 20 paths on layer `BOM DJN` (x 564-643,
   y 577-583); the customer is on `BOM CUS`, the title on `BOM TTL`. So the
   title-block fields of a sheet with no text layer can be located by LAYER and
   OCR'd in isolation, instead of OCR'ing the whole page and guessing which
   token is which. This could shrink the vector-only NEEDS_REVIEW floor. Do not
   promote such a sheet to PASS without Sam deciding what "verified" means for
   an OCR'd field.
2. **Geometry is pre-sorted by meaning.** Dimension geometry (46 paths on
   131-A5, 455 on 151-A1) is separable from part outlines, hidden lines and the
   border without inferring it from shape.

Unmeasured: only the 8 corpus drawings were probed, not the 61-drawing job;
`(none)`-layer content exists on every sheet (59-268 paths, 70-174 text spans)
and is uncharacterised; **whether the layer export is a plot setting that could
be off is unknown — Sam was asked and is "not sure".** Bubble-sized circles
were found by a crude shape test (4 on 131-A5, 20 on 011-CG) with no check that
they ARE bubbles.

### Dimensions on a PDF calibrate EACH OTHER — measured on 8601-131-A5
Sam asked whether adding a graphic line scale to every drawing would let
dimensions be checked on the PDF. Measured first: the distance between each
dimension's two EXTENSION lines, divided by its printed value —

| printed | extension-line spacing | pt per inch |
|---|---|---|
| 10.000" | 461.2 pt | 46.12 |
| 9.605"  | 442.9 pt | 46.11 |
| 4 1/2"  | 207.6 pt | 46.13 |
| 4.105"  | 189.4 pt | 46.14 |

Four dimensions, two directions, agreeing to **0.07%** — on a sheet whose title
block says `SCALE NTS`. So a view is internally to scale even when the sheet is
"not to scale", no scale bar is needed to find the factor, and a typed-in
dimension would stand out: Ø9/16 drawn at 1/2 is a 12.5% disagreement against
0.07% noise. PDF coordinates are not snapped to a coarse plot grid (smallest
coordinate steps 0.0001-0.04 pt).
- **Measure between EXTENSION lines, not along the dimension line.** The
  dimension line stops short at the arrowheads (449.64 pt for the 10" one) and
  gives 44.96 pt/in — a 2.5% error that would bury real findings.
- **The tolerance must be the dimension's ROUNDING, not a fixed percentage.**
  The same sheet prints `3/16" [5.02]`: 5.02 mm is 0.1975", which is exactly
  (10.000 - 9.605) / 2. The inch value is rounded to the nearest 1/16; the
  bracketed millimetre value is the true one. On a known-good drawing. A naive
  check would accuse it (5% off) and a naive chain-sum would too
  (3/16 + 9.605 + 3/16 = 9.98, not 10.000). Where a bracketed mm value exists
  it is the better number to test.
- This was paired BY HAND on the simplest sheet in the corpus. Pairing text to
  extension lines automatically, per view, on a sheet like 151-A1 (73 dimension
  texts) is the unsolved part, and on vector-only sheets the values must be
  OCR'd, fractions included.

### Sam's answers (verbatim where it matters)
- **DWG is readily available** and can be converted to DXF if necessary. This
  is the bigger fact: a DWG dimension stores its measured value separately from
  any typed override, and geometry has exact coordinates — no scale inference,
  no OCR, no tolerance guessing. NO DWG HAS BEEN SEEN YET. The `AM_*` layers
  suggest AutoCAD Mechanical, whose BOM/balloon objects may not be readable
  outside AutoCAD; unknown until a file is probed.
- **Real geometry/BOM errors, Sam's examples** ("far more than four ... I could
  sit here all day"): material in the BOM not matching what is drawn (drawn 1"
  thick AL, BOM calls 3/4" AL, or a different material such as CU); BOM bubbles
  not matching what they point at; "typed in" dimensions (a hole annotated
  Ø9/16" and drawn at 1/2"); a missing scale note under a specific part; an
  incorrect scale note; dimensions pulled from the wrong line/point; floating
  dimensions (not grabbing any point/line); unconnected lines (meant to meet at
  an endpoint/corner but fall short, run past, or run off at an angle).
  **This is a sample, not the catalog. Do not treat the list as complete.**

## FIRST LOOK INSIDE THE DWGs — five source drawings probed (Sam, 2026-12-01)

Sam sent native DWGs for 131-A5, 011-CG, 151-A1, 205-I and 202-I. All are
`AC1032` (AutoCAD 2018+ format), model space in inches. NOTHING is built; this
is what the files contain, measured, so the design starts from facts.

**Reader: `ezdwg` 0.22 from PyPI** (Rust core, no AutoCAD, no converter) opened
all five and decoded LINE / LWPOLYLINE / ARC / CIRCLE / TEXT / MTEXT / INSERT /
LEADER / HATCH / DIMENSION with layers. It lives only in a scratch venv; it is
NOT a project dependency and nobody has vetted it for shipping. (Building
LibreDWG from a downloaded tarball was refused by the session's permission
layer — do not retry that route without Sam.)

**1. The vector-text trap does not exist at the DWG level.** `8601-205-I` is
vector-only as a PDF (~70 native chars, OCR-only). Its DWG holds 204 TEXT
entities as plain strings. Every title-block value sits on its own layer:
`BOM CUS` = project number, `BOM DJN` = discrete job numbers, `BOM TTL` =
drawing number, on all five files.

**2. A typed-in dimension is a direct lookup.** Each DIMENSION stores
`actual_measurement` separately from its `text` override; `<>` in the text means
"the measured value goes here" (`'<>%%p.020"'` → 9.605 ±.020"). Text with no
`<>` is a typed value. **Across all five drawings: 135 dimensions, ZERO typed
over** — so the check is silent on known-good drawings. It has never been seen
to FIRE; that needs a known-bad DWG.

**3. Scale factors are stored, exactly.** On 011-CG the 13 dimensions in style
`Standard 1X$0` have measured/drawn = 1.000000 and the 8 in `Standard X4` have
exactly 0.250000 — and the sheet carries the note
`(REFERENCE DIMENSIONS) - 4X SCALE`. So a scale note can be checked against the
style of the dimensions it governs. The Model layout's `plot_scale` is also
stored: 131-A5 = 1 : 1.5608757, i.e. 46.13 pt/in — the exact figure measured
off the PDF in the entry above.

**4. The BOM is an AutoCAD MECHANICAL parts list, and this reader cannot read
its rows.** The files hold `ACMBOM` / `ACMBOMROW` / `ACMPARTLIST` /
`ACMDATAENTRY` objects. Row counts match the PDF exactly (011-CG: 48 `ACMBOMROW`
vs 48 rows extracted from the PDF; 131-A5: 8 vs 8; 151-A1: 39), so that IS the
BOM — but `ezdwg` only lists these objects, it does not decode them. 205-I and
202-I have no BOM objects. Options, undecided: take BOM text from the PDF (works
today on readable sheets) and geometry from the DWG; or have AutoCAD Mechanical
export the BOM; or decode the objects ourselves (unknown effort).

**5. Bubbles are plain geometry, not smart balloons.** On 011-CG: 20 circles on
layer `D` (radius 4.82), each containing exactly one number TEXT, plus 18
three-point LEADERs on `AM_5`. Numbers found: 1-7, 9-16, 19 (4, 5, 6 and 10
twice). The BOM has 48 items. **So "every BOM row has a bubble" is FALSE on a
known-good drawing — do not build it.** "Every bubble number exists in the BOM"
holds here. What a bubble's leader POINTS AT has not been examined.

**6. "Floating dimension = non-associative" would be WRONG.** `DIMASSOC` objects
exist for only 7 of 22 dimensions on 011-CG, 1 of 8 on 131-A5, 36 of 72 on
151-A1, and 0 on 205-I and 202-I. Most dimensions on good drawings are not
associative. The usable test is whether the anchor points sit on geometry:
208 of 259 anchors lie exactly on top-level geometry, 36 are farther than 0.05"
(expected: 86-299 INSERT blocks per busy sheet were NOT expanded in this probe),
and **15 sit within 0.05" of geometry without touching it.** One is concrete on
131-A5: the 9.605" hole-to-hole dimension has one anchor exactly on a hole
centre (36.9661, 44.549) and the other 0.010" ABOVE the opposite hole centre
(46.5711, 44.559). The value is unaffected because the dimension is horizontal.
Whether that is an error by Sam's standard is HIS call — ask, do not decide.

**7. Near-miss line ends exist on good drawings.** Endpoints of non-annotation
lines that come within 0.03" of another endpoint without meeting: 0 on 131-A5,
205-I, 202-I; **21 on 011-CG and 93 on 151-A1** (of those 114: 14 under
0.0001", 56 between 0.0001" and 0.001", 27 between 0.001" and 0.01", 17 above).
Some will be legitimately separate features. Endpoint-to-mid-line (falls short /
runs past) was not tested. The threshold and what counts are Sam's to define,
and it needs a known-bad example before it can be trusted either way.

**8. The DWG and the PDF can disagree — in both directions.** The 205-I DWG
reads `8601-205-I`, project `8601`, `CAL8601N071CG, 081CG`: the wrong-job
"8600" that the REV 1 PDF carries has been corrected in the source. The 202-I
DWG STILL reads `REFERENCE BILL OF MATERIAL # 8602-011,021,...`. Checking the
DWG is therefore not the same as checking what was issued; any DWG-based check
must also establish which PDF the DWG corresponds to. (The uploaded filenames
read `REV _ SHT 1 OF 1` — no revision in the name.)

## Sam's rulings on the geometry checks, and where the drawings are heading (2026-12-01)

Answers to the four questions raised by the DWG probe above. These are Sam's
decisions, recorded in his terms.

- **CORRECTION to my own wording.** I reported "every BOM row has a bubble" as a
  rule that turned out false. Sam never said it — it was MY guess, and the data
  disproved my guess, not his rule. His rule: **"every bubble should always be
  labelled according to the correct BOM row."** i.e. the number in a bubble must
  be the BOM row of the thing it points at. Bubble -> BOM, never BOM -> bubble.
- **Dimension anchors (decided).** "Anchor points should always sit on real
  geometry or a point directly based on geometry such as the center of an
  arc/circle." So an anchor near geometry but not on it IS an error. By that
  rule the 131-A5 anchor recorded above (0.010" above a hole centre) is a
  finding on a drawing the corpus calls known-good; the corpus ground truth for
  131-A5 covers TEXT errors only and says nothing about its geometry. Derived
  points to allow, at minimum: endpoints, circle/arc centres. Midpoints,
  intersections, quadrants and points ON a line were NOT discussed — ask before
  treating them as errors or as allowed.
- **Unconnected lines (NOT decided — Sam does not know how to discriminate
  either).** "Some features have legitimate gaps, but that's where geometric
  discrimination is needed and I don't know how to solve it." His suggestion,
  offered tentatively: endpoints not touching that are within 0.XXX" of each
  other, possibly only where closing the gap "would create a solid shape".
  The distance is literally unspecified ("0.XXX"). Treat this as an open design
  problem to be worked against a known-bad example, not a rule to implement.
- **BOM source.** CSV exports of the BOM are available. The shop is moving to a
  NEW TEMPLATE, "almost identical, but uses tables", and to VANILLA AutoCAD
  "soon" — so the AutoCAD Mechanical parts-list objects (`ACMBOM*`) that the
  reader could not decode are on their way out. Do not spend effort decoding
  them. Sam offered to make the known-bad DWG in the new template; accepted.
  NO new-template file has been seen: whether the reader decodes its tables is
  unknown until one is probed.
- **`ezdwg` cannot write these drawings back.** Asked whether it can edit DWGs:
  it has an edit/write API, but on 131-A5 a lossless edit is refused outright,
  and the lossy path fails to write 209 entities (all 8 dimensions, hatches,
  leaders, splines, the parts list). So it is read-only for our purposes, which
  is what "never modify the original" wants anyway, and it means known-bad
  fixtures must come from AutoCAD, not from us mutating good files.

## Approval queue (ManualQ)

In auto permission mode, Claude Code's classifier sometimes hard-blocks an action the work needs. Chat consent cannot override it, since the classifier never sees the conversation, and Claude cannot grant itself permissions. The protocol:

1. **Queue the atom, keep moving.** When a task hits a blocked step, record only the exact blocked action in `.claude/state/approval-queue.md`: what was blocked, why it matters, and the minimal approval that clears it. Distill recurring needs into a narrow standing allow rule; one-off blocks stay single items. Finish every branch of the work that does not depend on the blocked step, and note the parked dependents in the queue entry.
2. **Header every reply, but only while items are pending.** While the queue holds any item under Pending, every reply opens with one line: the hourglass character, then "Approval queue (N): " and the item titles joined by "; ". An empty queue shows no header, ever. Every session checks the queue file at start; this instruction is the mechanism that makes new sessions pick it up.
3. **Batch on the user's signal; the manual window is surgical.** When the user switches to manual mode and says go, present the whole queue as one numbered package in minimal form: for each item, the exact action, its worst case, and how many permission prompts it will cost. The user approves, amends, or rejects per item. During the window, execute only the approved items and nothing else: every prompt the user taps must map one-to-one onto the package. Then tell the user to switch back to auto, and only then run the parked dependents and anything the approval unblocked. Work that could run in auto never runs in manual; the user's approval taps are spent only on what needs them. Move executed items to the queue file's Cleared section.

   End-of-window message: once the window's items are done, say only that the approved tasks completed and the user can switch back to auto. Nothing else: no asides, no discoveries, no corrections. Anything else worth saying waits until auto is restored.

   Chain exception: when a blocked step's successors will foreseeably be blocked too, queue and present them as one chain and stay in manual until the whole chain is reviewed and done. The goal is minimum total manual time, not the fewest steps per switch. Auto-safe work still waits for auto even inside a chain window.
4. **Honesty guard.** The queue exists because the classifier cannot see conversation context, not to launder risk. If something was blocked for a good reason, say that instead of queueing it. Drop stale items with a note, never silently.
5. **Retire recurring approvals.** When a category of block keeps recurring, propose a narrow standing allow rule in `.claude/settings.json` (checked before the classifier, and deterministic) as its own queue item, so each approval the user grants makes future asks rarer.

Manual-mode note: the package is the decision layer; the harness still shows one prompt per executed action, and those prompts should match the package exactly. A prompt that does not match the package is a red flag, and the user should reject it.
