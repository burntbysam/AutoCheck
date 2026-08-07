"""The rule engine: evaluate rules against sheets, emit findings, enforce the
reconciliation invariant, and guarantee the correctness principle.

Guarantees:
  * Every applicable rule on every page yields an explicit CheckOutcome
    (PASS / FAIL / NEEDS_REVIEW). Silence is never PASS.
  * A sheet that could not be read with confidence (no native text layer,
    unrecognized template, low extraction confidence) always contributes a
    NEEDS_REVIEW outcome, so it can never earn a clean stamp — the vector-text
    trap is closed here at the engine level, independent of any single rule.
  * Per page, per scanning rule: raw_matches == surviving + suppressed is
    asserted (Reconciliation.require) and a violation HALTS the run.
  * Suppression is applied through a config-driven hook that is EMPTY in v1.0
    (no 300-series, no BUS SECTION); suppressed is therefore always 0, but the
    invariant is still checked.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import (
    CheckOutcome,
    DocumentReport,
    Finding,
    PageReport,
    Reconciliation,
    Region,
    RuleClass,
    Severity,
    Status,
    TemplateFamily,
    TextLayer,
)
from .conditions import PRIMITIVES
from .loader import RuleDef, load_rules

# Below this extraction confidence a sheet is treated as not confidently readable.
CONFIDENCE_THRESHOLD = 0.75


@dataclass
class DocContext:
    """Document-level facts a per-sheet check may need."""

    source_path: str
    page_count: int


def _sheet_needs_review(sheet) -> tuple[bool, str]:
    """Is this sheet not confidently readable? Returns (needs_review, reason)."""
    if sheet.text_layer is not TextLayer.NATIVE_TEXT:
        return True, f"no usable text layer ({sheet.text_layer.value}) — OCR, verify manually"
    if sheet.template is TemplateFamily.UNKNOWN:
        return True, "unrecognized title-block template — verify manually"
    if sheet.extraction_confidence < CONFIDENCE_THRESHOLD:
        return True, "low extraction confidence — verify manually"
    return False, ""


def _apply_suppression(findings: list[Finding], sheet, rule: RuleDef):
    """Config-driven suppression hook. v1.0 ruleset is EMPTY: nothing is
    suppressed. Returns (surviving, suppressed). Kept so the reconciliation
    invariant is real and future suppression rules plug in here, not in code."""
    if not rule.suppression:
        return findings, []
    # (reserved) evaluate rule.suppression against each finding here.
    return findings, []


def _inject(params: dict, rule: RuleDef) -> dict:
    p = dict(params)
    p["_rule_id"] = rule.id
    p.setdefault("title", rule.title)
    p.setdefault("severity", rule.severity)
    p.setdefault("rule_class", rule.rule_class)
    p.setdefault("category", rule.category)
    if rule.message and "message" not in p:
        p["message"] = rule.message
    return p


def evaluate_sheet(sheet, ctx, rules: list[RuleDef], doc: DocContext) -> PageReport:
    report = PageReport(
        page_no=sheet.page_no,
        sheet_type=sheet.sheet_type,
        template=sheet.template,
        text_layer=sheet.text_layer,
    )

    needs_review, nr_reason = _sheet_needs_review(sheet)

    # Engine-level extraction gate: an unreadable sheet always carries a
    # NEEDS_REVIEW finding so it can never be clean (correctness principle).
    if needs_review:
        report.outcomes.append(
            CheckOutcome(
                rule_id="extraction.confidence",
                page_no=sheet.page_no,
                status=Status.NEEDS_REVIEW,
                finding=Finding(
                    rule_id="extraction.confidence",
                    title="Sheet could not be read with confidence",
                    severity=Severity.WARNING,
                    status=Status.NEEDS_REVIEW,
                    page_no=sheet.page_no,
                    region=Region.UNKNOWN,
                    sheet_type=sheet.sheet_type,
                    message=f"NEEDS REVIEW — {nr_reason}. This sheet was not fully "
                            f"checked and must be verified by hand.",
                    confidence=sheet.extraction_confidence,
                ),
                skipped_reason=nr_reason,
            )
        )

    for rule in rules:
        if not rule.applies_to(sheet):
            continue

        # Missing required reference data -> self-disable to NEEDS_REVIEW, never PASS.
        if rule.required_context and not ctx.has(*rule.required_context):
            missing = [f for f in rule.required_context if not ctx.has(f)]
            if _rc(rule) is RuleClass.EXTRINSIC:
                # Extrinsic check with no data source is SKIPPED, not sheet-tainting:
                # the tool must be fully useful on intrinsic rules alone. Recorded
                # (finding=None) so the run summary can report it as skipped, but it
                # does NOT prevent a clean stamp.
                report.outcomes.append(
                    CheckOutcome(
                        rule_id=rule.id, page_no=sheet.page_no, status=Status.NEEDS_REVIEW,
                        skipped_reason=f"missing reference data: {', '.join(missing)}",
                    )
                )
            else:
                # Intrinsic check that genuinely cannot run (e.g. contamination with
                # no job number given) -> tainting NEEDS_REVIEW: the drawing was not
                # checked and must not read clean.
                report.outcomes.append(
                    CheckOutcome(
                        rule_id=rule.id, page_no=sheet.page_no, status=Status.NEEDS_REVIEW,
                        skipped_reason=f"missing job context: {', '.join(missing)}",
                        finding=Finding(
                            rule_id=rule.id, title=rule.title, severity=Severity.WARNING,
                            rule_class=RuleClass.INTRINSIC, status=Status.NEEDS_REVIEW,
                            page_no=sheet.page_no, region=Region.UNKNOWN,
                            sheet_type=sheet.sheet_type,
                            message=f"NEEDS REVIEW — {rule.title}: cannot check without "
                                    f"{', '.join(missing)} in the job context.",
                            confidence=0.4,
                        ),
                    )
                )
            continue

        fn = PRIMITIVES[rule.check]
        result = fn(sheet, ctx, _inject(rule.params, rule), doc)
        surviving, suppressed = _apply_suppression(result.findings, sheet, rule)

        # Reconciliation invariant (hard stop on violation).
        recon = Reconciliation(
            page_no=sheet.page_no,
            rule_id=rule.id,
            raw_matches=result.raw_matches,
            surviving_findings=len(surviving),
            suppressed_matches=len(suppressed),
        )
        recon.require()
        report.reconciliations.append(recon)

        for f in surviving:
            f.suppressed = False
            report.outcomes.append(
                CheckOutcome(rule_id=rule.id, page_no=sheet.page_no, status=f.status, finding=f)
            )
        for f in suppressed:
            f.suppressed = True

        if not surviving:
            # No error found. If the sheet isn't confidently readable, we cannot
            # honestly claim PASS — record NEEDS_REVIEW for this rule instead.
            if needs_review:
                report.outcomes.append(
                    CheckOutcome(
                        rule_id=rule.id, page_no=sheet.page_no, status=Status.NEEDS_REVIEW,
                        skipped_reason="sheet not confidently readable",
                    )
                )
            else:
                # A PASS carries how much the rule actually looked at, so a check
                # that inspected NOTHING cannot be reported as a check that ran.
                report.outcomes.append(
                    CheckOutcome(rule_id=rule.id, page_no=sheet.page_no,
                                 status=Status.PASS, examined=result.examined)
                )

    return report


def _rc(rule: RuleDef) -> RuleClass:
    return RuleClass(rule.rule_class)


def evaluate_document(sheets, ctx, rules: list[RuleDef] | None = None) -> DocumentReport:
    """Evaluate every sheet of one document and return a DocumentReport."""
    if rules is None:
        rules = load_rules()
    source = sheets[0].source_path if sheets else ""
    # AutoCheck's own findings summary is not a drawing under test. Excluding it
    # from the page count too, so "SHEET x OF y" is judged against the real
    # drawing pages rather than our appended report.
    drawings = [s for s in sheets if not s.is_report_page]
    doc = DocContext(source_path=source, page_count=len(drawings))
    report = DocumentReport(source_path=source)
    for sheet in drawings:
        report.page_reports.append(evaluate_sheet(sheet, ctx, rules, doc))
    _evaluate_document_rules(drawings, ctx, rules, doc, report)
    return report


def _evaluate_document_rules(drawings, ctx, rules, doc, report) -> None:
    """Run rules scoped to the whole document, once.

    Some fields are printed once per SET rather than once per sheet — the FAB
    form carries ``Customer:`` only on its second-to-last page. Asking such a
    question per page raises a false alarm on every page that legitimately does
    not carry the field. These rules see all the sheets and answer once.

    The outcome is attached to the page the finding actually belongs to, so the
    markup lands on the right sheet and ``is_clean`` still accounts for it.
    """
    if not drawings:
        return
    by_page = {pr.page_no: pr for pr in report.page_reports}
    first = report.page_reports[0]

    for rule in rules:
        if not (rule.enabled and rule.is_document_scoped):
            continue

        # Applicability is decided HERE, exactly as it is for page-scoped rules,
        # and a rule that applies to nothing records NOTHING. Letting the
        # primitive answer "no applicable sheets" produced an affirmative PASS
        # that had examined zero sheets — a fab rule reporting a clean result on
        # a main-template drawing it never looked at. That is the hollow pass
        # this project keeps re-learning, and it does not get to come back
        # through a new door.
        applicable = [s for s in drawings if rule.applies_to_document_sheet(s)]
        if not applicable:
            continue

        if rule.required_context and not ctx.has(*rule.required_context):
            missing = [f for f in rule.required_context if not ctx.has(f)]
            first.outcomes.append(
                CheckOutcome(
                    rule_id=rule.id, page_no=first.page_no, status=Status.NEEDS_REVIEW,
                    skipped_reason=f"missing reference data: {', '.join(missing)}",
                )
            )
            continue

        result = PRIMITIVES[rule.check](applicable, ctx, _inject(rule.params, rule), doc)
        surviving, suppressed = _apply_suppression(result.findings, None, rule)

        recon = Reconciliation(
            page_no=first.page_no, rule_id=rule.id,
            raw_matches=result.raw_matches,
            surviving_findings=len(surviving),
            suppressed_matches=len(suppressed),
        )
        recon.require()
        first.reconciliations.append(recon)

        for f in surviving:
            f.suppressed = False
            target = by_page.get(f.page_no, first)
            target.outcomes.append(
                CheckOutcome(rule_id=rule.id, page_no=f.page_no, status=f.status, finding=f)
            )

        if not surviving:
            # A document-scoped rule reads the SET, so it is not gated by any one
            # sheet's readability — but a rule that examined nothing still must
            # not be counted as coverage.
            first.outcomes.append(
                CheckOutcome(rule_id=rule.id, page_no=first.page_no,
                             status=Status.PASS, examined=result.examined)
            )
