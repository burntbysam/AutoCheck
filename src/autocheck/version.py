"""What build am I?

``__version__`` is the human version. ``build_id`` is what the updater actually
compares — it changes on every CI build, so a rebuilt-but-same-version binary is
still recognised as newer.

A ``build_info.json`` is written by CI and bundled into the executable. Running
from source there is none, and the build id is ``dev`` (never auto-updates).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

__version__ = "1.0.0"


def _bundle_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent


def build_info() -> dict:
    """Version / build id / commit of this binary. Never raises."""
    info = {"version": __version__, "build_id": "dev", "commit": ""}
    try:
        p = _bundle_dir() / "build_info.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                info.update({k: data[k] for k in ("version", "build_id", "commit")
                             if k in data})
    except Exception:  # noqa: BLE001
        pass
    return info


def build_id() -> str:
    return str(build_info().get("build_id") or "dev")


def version_string() -> str:
    i = build_info()
    b = i.get("build_id")
    return f"{i.get('version', __version__)} (build {b})" if b and b != "dev" \
        else f"{i.get('version', __version__)} (dev)"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))
