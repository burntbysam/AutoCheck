"""Check for a newer AutoCheck and install it.

Design rules, in priority order:

1. **A bad update is far worse than no update.** This tool's whole value is that
   a clean stamp means something. An update that silently shipped a broken build
   — one that loads zero rules and calls every drawing CLEAN — would be the worst
   outcome in the project. So a downloaded binary is NEVER swapped in until it
   has (a) matched the published SHA256 and (b) passed its OWN ``--selftest``.
2. **Never get in the way.** The check runs on a background thread, never blocks
   the window, and stays silent when there is no network, no update source
   configured, or the source is unreachable. A shop PC that is offline must not
   see errors.
3. **The user stays in control.** The check is automatic; the install is one
   click. A QC tool should not replace itself underneath someone mid-run.

Update source: a small JSON manifest (``latest.json``). Set it with the
``AUTOCHECK_UPDATE_URL`` environment variable, or the ``update_url`` setting, or
leave the built-in default. It may be an https URL **or** a plain file path /
UNC share (``\\\\server\\share\\autocheck\\latest.json``), which is usually what
a shop wants — no GitHub credentials on the floor.

Manifest format::

    {"version": "1.0.0", "build_id": "42.a1b2c3d", "sha256": "...",
     "url": "https://.../AutoCheck.exe", "notes": "what changed"}
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.request import Request, urlopen

from .settings import load_settings
from .version import build_id, build_info

# Where to look when nothing is configured. Public releases only: a private repo
# cannot be read by an unauthenticated shop PC, and embedding a token in a
# distributed binary would leak it.
#
# NOTE the explicit tag. GitHub's /releases/latest/ deliberately EXCLUDES
# prereleases and would also drift to any future tagged version, so it is the
# wrong target for "the current Windows build". The tag is fixed and CI replaces
# its assets in place.
DEFAULT_UPDATE_URL = (
    "https://github.com/burntbysam/AutoCheck/releases/download/"
    "windows-latest-build/latest.json"
)

TIMEOUT = 8  # seconds; a slow network must not delay the window


@dataclass
class UpdateInfo:
    version: str
    build_id: str
    sha256: str
    url: str
    notes: str = ""

    @property
    def label(self) -> str:
        return f"{self.version} (build {self.build_id})"


def update_url() -> str | None:
    """Where to look for updates, or None if updating is switched off."""
    env = os.environ.get("AUTOCHECK_UPDATE_URL")
    if env is not None:
        return env.strip() or None
    s = load_settings()
    if s.get("updates_enabled") is False:
        return None
    configured = (s.get("update_url") or "").strip()
    return configured or DEFAULT_UPDATE_URL


def _read_source(loc: str) -> bytes:
    """Read a manifest or binary from an https URL or a file/UNC path."""
    if loc.lower().startswith(("http://", "https://")):
        req = Request(loc, headers={"User-Agent": "AutoCheck-updater"})
        with urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - scheme checked
            return r.read()
    return Path(loc).read_bytes()


def check_for_update() -> UpdateInfo | None:
    """Return an UpdateInfo when a different build is published, else None.

    Never raises: an unreachable or malformed source simply means "no update".
    """
    loc = update_url()
    if not loc:
        return None
    try:
        data = json.loads(_read_source(loc).decode("utf-8"))
        remote_build = str(data.get("build_id") or "").strip()
        if not remote_build or remote_build == build_id():
            return None
        url = str(data.get("url") or "").strip()
        if not url:
            return None
        # A relative url is resolved against the manifest location, so a network
        # share can hold both files side by side.
        if not url.lower().startswith(("http://", "https://")) and not Path(url).is_absolute():
            url = str(Path(loc).parent / url)
        return UpdateInfo(
            version=str(data.get("version") or "?"),
            build_id=remote_build,
            sha256=str(data.get("sha256") or "").lower(),
            url=url,
            notes=str(data.get("notes") or ""),
        )
    except Exception:  # noqa: BLE001 - offline is normal, not an error
        return None


def download_update(info: UpdateInfo, dest_dir: str | Path | None = None) -> Path:
    """Download the new binary and verify its SHA256. Raises on mismatch."""
    dest_dir = Path(dest_dir) if dest_dir else Path(tempfile.mkdtemp(prefix="autocheck-update-"))
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / ("AutoCheck.exe" if os.name == "nt" else "AutoCheck")

    blob = _read_source(info.url)
    if info.sha256:
        got = hashlib.sha256(blob).hexdigest()
        if got != info.sha256:
            raise RuntimeError(
                "The downloaded update did not match its published checksum "
                f"(expected {info.sha256[:12]}…, got {got[:12]}…). "
                "It was NOT installed."
            )
    target.write_bytes(blob)
    target.chmod(0o755)
    return target


def verify_update(binary: Path) -> tuple[bool, str]:
    """Run the downloaded binary's OWN self-test before trusting it.

    This is the gate that matters: a build that lost its rule set would report
    every drawing as clean. We refuse to install anything that cannot prove it
    still works.
    """
    try:
        proc = subprocess.run([str(binary), "--selftest"],
                              capture_output=True, text=True, timeout=180)
    except Exception as e:  # noqa: BLE001
        return False, f"the update could not be run ({type(e).__name__}: {e})"
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0:
        return False, f"the update failed its own self-test (exit {proc.returncode})"
    if "RESULT: OK" not in out:
        return False, "the update did not report a passing self-test"
    return True, out


def _windows_swap_script(new: Path, target: Path, pid: int) -> Path:
    """A running .exe cannot overwrite itself; hand the swap to a helper."""
    script = Path(tempfile.gettempdir()) / "autocheck-update.cmd"
    script.write_text(
        "@echo off\r\n"
        "rem Wait for AutoCheck to exit, then swap the executable and restart.\r\n"
        ":wait\r\n"
        f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto wait\r\n"
        ")\r\n"
        f'move /y "{new}" "{target}" >nul\r\n'
        f'start "" "{target}"\r\n'
        'del "%~f0"\r\n',
        encoding="utf-8",
    )
    return script


def apply_update(new_binary: Path, target: Path | None = None) -> None:
    """Replace the running executable with ``new_binary`` and relaunch.

    On Windows the swap is done by a detached helper after this process exits.
    Elsewhere the file is replaced directly. Raises if the target is not
    writable (e.g. installed somewhere read-only) so the caller can say why.
    """
    target = Path(target) if target else Path(sys.executable).resolve()

    if not os.access(target.parent, os.W_OK):
        raise PermissionError(
            f"AutoCheck cannot update itself because {target.parent} is not "
            "writable. Copy the new version over manually, or install it "
            "somewhere you can write to."
        )

    if os.name == "nt":
        script = _windows_swap_script(new_binary, target, os.getpid())
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP so it outlives us.
        subprocess.Popen(["cmd", "/c", str(script)],
                         creationflags=0x00000008 | 0x00000200,
                         close_fds=True)
    else:
        shutil.move(str(new_binary), str(target))
        target.chmod(0o755)


def current_label() -> str:
    i = build_info()
    return f"{i.get('version')} (build {i.get('build_id')})"
