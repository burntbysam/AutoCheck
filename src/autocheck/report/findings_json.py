"""Per-run JSON findings dump (pydantic ``model_dump``)."""

from __future__ import annotations

import json
from pathlib import Path

from ..models import DocumentReport


def write_findings_json(document_report: DocumentReport, path) -> Path:
    """Serialize a ``DocumentReport`` to JSON at ``path``. Returns the Path.

    Uses pydantic ``model_dump(mode="json")`` so enums/bboxes serialize cleanly,
    and augments with the derived roll-ups (status, is_clean, b_count) that are
    computed properties rather than stored fields.
    """
    path = Path(path)
    payload = document_report.model_dump(mode="json")
    payload["derived"] = {
        "document_status": document_report.document_status.value,
        "is_clean": document_report.is_clean,
        "b_count": document_report.b_count,
        "num_findings": len(document_report.all_findings),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path
