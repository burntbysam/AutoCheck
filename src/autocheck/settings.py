"""Remembering what the user typed last time.

The packaged app is a single file that may sit anywhere, so settings live in the
user's own profile rather than next to the executable — a USB stick or a
read-only folder must not break it.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def settings_dir() -> Path:
    """Per-user config location."""
    if os.name == "nt":
        base = os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base) / "AutoCheck"


def settings_path() -> Path:
    return settings_dir() / "settings.json"


def load_settings() -> dict:
    """Never raise: bad or missing settings must not stop the app opening."""
    try:
        p = settings_path()
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:  # noqa: BLE001
        pass
    return {}


def save_settings(data: dict) -> None:
    """Best effort — a read-only profile must not break a check run."""
    try:
        d = settings_dir()
        d.mkdir(parents=True, exist_ok=True)
        settings_path().write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
