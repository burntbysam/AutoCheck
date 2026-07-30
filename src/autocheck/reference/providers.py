"""Reference-data providers behind a single interface.

A provider yields a JobContext. v1.0 ships the manual (YAML) provider fully; the
file (CSV/Excel) provider is a documented stub so extrinsic data-source
integration can land later without touching rules or the engine.
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..models import JobContext
from .context import load_job_context


class ReferenceProvider(Protocol):
    """Anything that can produce a JobContext for a run."""

    def get_context(self) -> JobContext: ...


class ManualYamlProvider:
    """The v1.0 provider: a small hand-written YAML file per job."""

    def __init__(self, path: str | Path | None):
        self.path = path

    def get_context(self) -> JobContext:
        return load_job_context(self.path)


class FileProvider:
    """STUB — CSV/Excel-backed reference data (engineering BOM, work order).

    Not implemented in v1.0 by design (no data-source integration this milestone).
    Present so extrinsic rules have a home to bind to. Calling get_context returns
    an empty context, which makes every extrinsic rule self-disable to
    NEEDS_REVIEW — the correct, safe behavior until this is wired.
    """

    def __init__(self, path: str | Path | None = None):
        self.path = path

    def get_context(self) -> JobContext:
        # Intentionally empty until CSV/Excel ingestion is implemented.
        return JobContext()
