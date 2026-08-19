# AutoCheck Rule Catalog (SOP)

Plain-English catalog of every implemented rule, for department SOP. One entry per
rule. Each rule is defined declaratively in `src/autocheck/rules/defs/*.yaml` and
emits `Finding` objects; rules never draw anything.

Every check resolves to **PASS** (checked, no error), **FAIL** (checked, error
found — markup written), or **NEEDS_REVIEW** (could not be checked with
confidence — stamped and reported as loudly as FAIL, never treated as clean).

**Class:** *Intrinsic* rules are answerable from the PDF alone. *Extrinsic* rules
compare against the job's external source of truth (the `--job` YAML); when the
data they need is missing they self-disable to NEEDS_REVIEW, never PASS.

---

## Status legend for this document
- ✅ implemented and verified against the corpus
- 🚧 implemented, verification pending
- ⏳ planned for v1.0, not yet implemented
- 🔒 interface only (extrinsic; disabled without reference data in v1.0)

---

## Intrinsic — Title block

### ✅ TB-JOB-POPULATED · TB-CUSTOMER-POPULATED · TB-DWGNO-POPULATED · TB-SCALE-POPULATED
Every required title-block field is filled in — no blanks, no `XXXX`, no leftover
template placeholders. Exception: `NTS` is a legitimate value under **SCALE**.
(Shipped as one rule per field rather than the single `TB-COMPLETE` originally
sketched, so the markup can point at the specific field that is wrong.)
- **FAIL** when the field is blank or contains a placeholder token.
- **NEEDS_REVIEW** when the field cannot be located at all.
- **Region:** title_block. **Applies to:** the MAIN template.

### ⏳ TB-DATE-FORMAT — Date formatting conforms
Revision-block dates match the shop standard `M/D/YY`.

### ⏳ TB-REV-FORMAT — Revision formatting conforms
Revision value matches the expected revision format.

### ✅ TB-DWGNO-FORMAT — Drawing-number pattern
The drawing number matches `[JOB#]-XXX-Y[Y[Y]]` (numeric job prefix, 3-digit run,
1–3-char type suffix), e.g. `8601-131-A5`.

### ✅ TB-CUSTOMER-MATCHES · TB-PO-MATCHES · TB-PROJECT-MATCHES — Field matches the job
The `CUST`, `CUSTOMER P.O. No.` and `FOR` fields on a drawing sheet must match
the customer, P.O. and project entered in AutoCheck for this job. These exist
because a test run against a deliberately wrong job context (2026-08-19) proved
the three fields were never compared to anything — only `CUST`'s populated-ness
was checked.
- **FAIL** when the printed value differs, naming both values. Case, spacing and
  trailing punctuation differences are not errors.
- **NEEDS REVIEW** when the field cannot be read off an otherwise-readable title
  block. `FOR` and `CUSTOMER P.O.` have no POPULATED rule, so silence here would
  let a readable sheet with the field missing pass clean.
- On a sheet whose title block could not be read at all, these are reported as
  not-performed rather than adding three more notes to a sheet that already says
  it must be verified by hand.
- Skipped (never PASS) when the value has not been entered in the window.

---

## Intrinsic — Internal consistency

### ✅ IC-SHEET-COUNT — "SHEET x OF y" agrees with page count
The "SHEET x OF y" callout agrees with the actual number of pages.

### ⏳ IC-SHEET-SEQ — Sheet numbering sequential, no gaps
Multi-sheet sets are numbered sequentially with no gaps.

### ✅ IC-BOM-ITEM-SEQ — BOM item numbers sequential and unique
BOM item numbers are sequential from 1 and unique (no duplicates, no gaps).
- **Applies to the MAIN template only.** Fabrication sheets number their items
  alphanumerically (`A.0100`) and are covered by FAB-ITEM-UNIQUE below.
- If a sheet has no numbered BOM rows this rule reports that it had **nothing to
  examine**, and the run summary lists it separately from the rules that ran. A
  check that inspected nothing is not coverage.

### ⏳ IC-PART-IN-BOM — Detail part numbers appear in the BOM
Every part number called out on a detail appears in that sheet's BOM.

### ⏳ REV-CONSISTENT — Revision block consistent with title block
The revision block is filled in and consistent with the title block's revision.

---

## Intrinsic — Contamination (ported from the v1.3 agent)

### ✅ CONTAM-JOB — Foreign job/project number on the sheet
Flags any job-shaped token whose prefix does not match this job's number (from the
`--job` whitelist). This is the whitelist replacement for the old 8576/8577
blacklist.
- **FAIL** for each unique occurrence (e.g. `8600-...` on an 8601 drawing).
- **Region:** wherever found (title_block, bom, ...), tracked per finding.
- **Corpus proof:** `8601-205-I` — "8600" ×3 → B=3. Vector-only, OCR-only.
- **Where it looks.** On a sheet whose title block CAN be read, the drawing's
  own identity fields are checked, and the `DISCRETE JOB NUMBERS` list is
  scanned tag by tag — every `CAL....N...` tag carries its own job code and
  each wrong one is its own error. (The list was invisible to this rule until
  a canary-job test run proved it, 2026-08-19.) The BOM body is deliberately
  NOT scanned, because drawings legitimately reference other jobs' parts —
  `8601-141F` lists `8576-14101-I` and that is correct, not contamination.
- **On a sheet whose title block CANNOT be read** (a vector-only sheet, where the
  text is drawn as line geometry), the OCR'd page text is the only identity
  available, so it is scanned. A job code counts when it is a drawing number
  (`8600-205-I`), an nVent tag (`CAL8600N071CG`), or a bare code in this job's
  own number family. A bare number outside the family is ignored: alloy `3003`
  and the year `2026` are the same shape as a job number.

> **Suppression:** SCRAPPED for v1.0 (no 300-series, no BUS SECTION). The
> config-driven suppression engine exists but ships with an empty ruleset; the
> reconciliation invariant `raw == surviving + suppressed` is still asserted per
> page (suppressed always 0).

---

## Intrinsic — Bill of Material (the FAB template, "F" sheets)

The fabrication sheets use a different form (`QR-4.04.16 Rev 4(b)`) with its own
fields, so the title-block rules above do not apply to them. These do.

### ✅ FAB-JOB-POPULATED — Job Number filled in
### ✅ FAB-DWGNO-POPULATED — Drawing Number filled in
### ✅ FAB-PAGE-CALLOUT — "Page X of Y" filled in
- **FAIL** if blank or a placeholder; **NEEDS_REVIEW** if the field cannot be
  located at all.

### ✅ FAB-ITEM-UNIQUE — Item numbers are used once each
Item numbers on the fabrication BOM (`A.0100`, `CF.12`, `AA.01`) must not repeat.
- **FAIL** for each repeat. Two rows cannot both be `A.0104`.
- **Gaps are NOT flagged, on purpose.** Missing numbers are normal in fabrication
  BOMs — items get dropped as a design settles. `8601-141F`, which is a clean
  drawing, skips CF.08, CF.11, CG.08, CG.17, CG.18, EA2.02, EA2.11, LS.09 and
  LS.10. A gap check would report nine errors on a good drawing.
- Bare assembly headings (`A`, `JB2`) repeat legitimately as group titles and are
  not treated as item numbers.

### ✅ FAB-CUSTOMER-MATCHES — Customer matches the job
The `Customer:` printed on the bill of material must be the customer entered in
AutoCheck for this job.
- **FAIL** when it names a different customer. This is the fabrication-BOM
  equivalent of a wrong job number: a bill of material carrying someone else's
  name is going to the wrong place.
- **NEEDS REVIEW** when no `Customer:` can be found anywhere in the set, and
  when no customer has been entered in the window (it cannot be compared, so it
  is never reported as a pass).
- **This rule is checked ONCE PER DOCUMENT, not once per page**, and that is
  deliberate. The form prints `Customer:` only on the second-to-last page —
  measured across all fourteen fabrication documents of job 8601, six-page sets
  carry it on page 5 and seven-page sets on page 6, with no other page holding
  the field at all. A per-page rule would raise a false review note on every
  other page: roughly seventy across one job.

---

## Extrinsic — interface only in v1.0 (🔒)

These are wired but self-disable to NEEDS_REVIEW without reference data:

### 🔒 EX-JOB-MATCH — Job number & customer vs. work order
### 🔒 EX-BOM-MATCH — BOM part numbers & quantities vs. engineering BOM
### 🔒 EX-RATINGS — Ratings vs. job spec

---

## Not-yet-automatable
Rules whose "correct answer" lives only in someone's head (no exportable source)
are recorded here and self-disable to NEEDS_REVIEW rather than guessing. *(none
recorded yet.)*
