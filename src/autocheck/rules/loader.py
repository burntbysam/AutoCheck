"""Load declarative rule definitions from YAML.

A rule file under ``rules/defs/*.yaml`` is either a mapping with a top-level
``rules:`` list, or a bare list of rule mappings. Each rule maps onto ``RuleDef``.
Rule authors write these; they never write Python (the checks live in
conditions.py and are referenced by ``check:``).
"""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from .conditions import PRIMITIVES

DEFS_DIR = Path(__file__).parent / "defs"


class RuleDef(BaseModel):
    id: str
    title: str
    severity: str = "error"
    rule_class: str = "intrinsic"          # intrinsic | extrinsic
    category: str = "B"                     # B/V/G/E
    enabled: bool = True

    required_context: list[str] = Field(default_factory=list)
    sheet_types: list[str] = Field(default_factory=lambda: ["*"])
    templates: list[str] = Field(default_factory=lambda: ["*"])
    regions: list[str] = Field(default_factory=list)   # informational
    requires_bom: bool = False

    # "page" (default) evaluates the rule once per sheet. "document" evaluates
    # it ONCE over the whole document.
    #
    # Some fields are printed once per SET, not once per sheet: the FAB form
    # carries "Customer:" only on its second-to-last page (measured across all
    # 14 fab documents in job 8601). A per-page rule for such a field fires on
    # every page that legitimately does not carry it — about 70 false notes
    # across one job — which is the false-accusation failure this tool must not
    # have. Document scope lets the rule ask "does this SET carry it, once,
    # correctly?" instead.
    scope: str = "page"                     # page | document

    check: str                              # primitive name in conditions.PRIMITIVES
    params: dict = Field(default_factory=dict)
    message: str = ""
    suppression: list[dict] = Field(default_factory=list)  # v1.0: always empty

    @property
    def is_document_scoped(self) -> bool:
        return self.scope == "document"

    def applies_to_document_sheet(self, sheet) -> bool:
        """Would this document-scoped rule look at this sheet?

        The engine uses this to decide whether the rule applies to the document
        at ALL. A rule that matches no sheet records nothing — a fab rule must
        not report an affirmative PASS on a main-template drawing it never
        examined.
        """
        if not (self.enabled and self.is_document_scoped):
            return False
        if getattr(sheet, "is_report_page", False):
            return False
        if "*" not in self.sheet_types and sheet.sheet_type not in self.sheet_types:
            return False
        if "*" not in self.templates and sheet.template.value not in self.templates:
            return False
        return True

    def applies_to(self, sheet) -> bool:
        if not self.enabled:
            return False
        if self.is_document_scoped:
            # Evaluated once over the whole document, never per sheet.
            return False
        if "*" not in self.sheet_types and sheet.sheet_type not in self.sheet_types:
            return False
        if "*" not in self.templates and sheet.template.value not in self.templates:
            return False
        if self.requires_bom and not sheet.is_bom_sheet:
            return False
        return True

    def validate_check(self) -> None:
        if self.check not in PRIMITIVES:
            raise ValueError(
                f"Rule {self.id!r} references unknown check {self.check!r}. "
                f"Known checks: {sorted(PRIMITIVES)}"
            )
        if self.scope not in ("page", "document"):
            raise ValueError(
                f"Rule {self.id!r} has scope {self.scope!r}; expected "
                f"'page' or 'document'."
            )


def _coerce(raw: dict) -> RuleDef:
    rule = RuleDef(**raw)
    rule.validate_check()
    return rule


def load_rules(defs_dir: str | Path | None = None) -> list[RuleDef]:
    """Load and validate every rule under the defs directory."""
    d = Path(defs_dir) if defs_dir else DEFS_DIR
    rules: list[RuleDef] = []
    seen: set[str] = set()
    for f in sorted(d.glob("*.yaml")):
        # encoding is EXPLICIT: read_text() defaults to the locale encoding, which
        # is cp1252 on a stock Windows box. Every rule message contains an em dash,
        # so on Windows the designer read "BOM â€” Item number..." on every markup.
        # Invisible on Linux, 100% reproducible on Windows.
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        items = data.get("rules", data) if isinstance(data, dict) else data
        if isinstance(items, dict):
            items = [items]
        for raw in items:
            rule = _coerce(raw)
            if rule.id in seen:
                raise ValueError(f"Duplicate rule id {rule.id!r} (in {f.name})")
            seen.add(rule.id)
            rules.append(rule)
    return rules
