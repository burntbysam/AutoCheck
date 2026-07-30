"""AutoCheck report + markup layer.

Consumes ``Finding`` / ``PageReport`` / ``DocumentReport`` (see ``models.py``)
and produces the annotated PDF copy, QC stamp, appended summary page, findings
JSON, and human-readable run summary. Never modifies the original PDF.
"""

from .annotate import annotate_finding
from .findings_json import write_findings_json
from .naming import output_name
from .run_summary import build_run_summary, write_run_summary
from .stamp import StampPlacement, find_placement, place_stamp
from .summary_page import append_summary_page
from .writer import write_annotated_pdf

__all__ = [
    "annotate_finding",
    "write_findings_json",
    "output_name",
    "build_run_summary",
    "write_run_summary",
    "StampPlacement",
    "find_placement",
    "place_stamp",
    "append_summary_page",
    "write_annotated_pdf",
]
