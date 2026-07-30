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

### ⏳ TB-COMPLETE — Required title-block fields populated
Every required title-block field is filled in — no blanks, no `XXXX`, no leftover
template placeholders. Exception: `NTS` is a legitimate value under **SCALE**.
- **FAIL** when a required field is blank or contains a placeholder token.
- **Region:** title_block.

### ⏳ TB-DATE-FORMAT — Date formatting conforms
Revision-block dates match the shop standard `M/D/YY`.

### ⏳ TB-REV-FORMAT — Revision formatting conforms
Revision value matches the expected revision format.

### ⏳ TB-DWGNO-FORMAT — Drawing-number pattern
The drawing number matches `[JOB#]-XXX-Y[Y[Y]]` (numeric job prefix, 3-digit run,
1–3-char type suffix), e.g. `8601-131-A5`.

---

## Intrinsic — Internal consistency

### ⏳ IC-SHEET-COUNT — "SHEET x OF y" agrees with page count
The "SHEET x OF y" callout agrees with the actual number of pages.

### ⏳ IC-SHEET-SEQ — Sheet numbering sequential, no gaps
Multi-sheet sets are numbered sequentially with no gaps.

### ⏳ IC-BOM-ITEM-SEQ — BOM item numbers sequential and unique
BOM item numbers are sequential and unique (no duplicates, no out-of-order rows).

### ⏳ IC-PART-IN-BOM — Detail part numbers appear in the BOM
Every part number called out on a detail appears in that sheet's BOM.

### ⏳ REV-CONSISTENT — Revision block consistent with title block
The revision block is filled in and consistent with the title block's revision.

---

## Intrinsic — Contamination (ported from the v1.3 agent)

### ⏳ CONTAM-JOB — Foreign job/project number on the sheet
Flags any job-shaped token whose prefix does not match this job's number (from the
`--job` whitelist). This is the whitelist replacement for the old 8576/8577
blacklist.
- **FAIL** for each unique occurrence (e.g. `8600-...` on an 8601 drawing).
- **Region:** wherever found (title_block, bom, ...), tracked per finding.
- **Corpus proof:** `8601-205-I` — "8600" ×3 → B=3. Vector-only, OCR-only.

> **Suppression:** SCRAPPED for v1.0 (no 300-series, no BUS SECTION). The
> config-driven suppression engine exists but ships with an empty ruleset; the
> reconciliation invariant `raw == surviving + suppressed` is still asserted per
> page (suppressed always 0).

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
