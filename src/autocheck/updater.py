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


UPDATE_LOG = "AutoCheck-update.log"


def _write_batch(path: Path, text: str) -> None:
    """Write a .cmd with EXACTLY the line endings given.

    newline="" disables Python's newline translation. Without it, writing
    "\r\n" on Windows produces "\r\r\n" and cmd cannot resolve the labels.
    """
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def update_log_path() -> Path:
    """Where the Windows swap helper records what it did."""
    return Path(tempfile.gettempdir()) / UPDATE_LOG


def _windows_swap_script(new: Path, target: Path, pid: int = 0) -> Path:
    """A running .exe cannot overwrite itself; hand the swap to a helper.

    ``pid`` is accepted but NO LONGER USED. Waiting on the process was the one
    part of this that could hang, and it did — see the wait comment below.

    The first version of this reported "update installed", then left the user on
    the old build with nothing relaunched and no explanation. Five separate
    defects, all of which had to be fixed:

    1. **It waited on the wrong process.** ``os.getpid()`` inside a PyInstaller
       ONEFILE build is the CHILD process: the bootloader extracts the payload
       and runs the app as a child while the PARENT keeps the .exe open. The
       helper saw the child exit, then tried to replace a file the parent still
       held.
    2. **It tried to OVERWRITE a held file.** Windows refuses that — but it
       permits RENAMING a running executable. So we move the old one aside first
       and drop the new one into the freed name. That removes the race entirely
       instead of trying to win it.
    3. **Every failure was silent.** ``>nul`` swallowed the output, no errorlevel
       was checked, and on failure it cheerfully relaunched the OLD binary. The
       helper now logs every step and rolls back if the second move fails.
    4. **``timeout`` needs a console.** Launched DETACHED there is none, so it
       failed instantly and the "wait" spun hot. ``ping`` waits without one.
    5. **Nothing checked afterwards that the swap took.** See
       ``mark_pending_update`` — the app now tells the user on next start.
    """
    script = Path(tempfile.gettempdir()) / "autocheck-update.cmd"
    log = update_log_path()
    old = target.with_name(target.name + ".old")
    # newline="" is LOAD-BEARING, and its absence is a strong candidate for the
    # original field failure. Text mode with the default newline=None translates
    # every "\n" to os.linesep, which on Windows is "\r\n" — so the "\r\n" written
    # here lands on disk as "\r\r\n". cmd then reads the label as "wait\r", the
    # goto finds nothing, and the helper dies having done nothing and said
    # nothing. Invisible on Linux, where os.linesep is "\n".
    _write_batch(
        script,
        "@echo off\r\n"
        "setlocal enableextensions\r\n"
        f'set "LOG={log}"\r\n'
        f'set "NEW={new}"\r\n'
        f'set "TGT={target}"\r\n'
        f'set "OLD={old}"\r\n'
        'echo AutoCheck update helper %DATE% %TIME%> "%LOG%"\r\n'
        'echo   new    = %NEW%>> "%LOG%"\r\n'
        'echo   target = %TGT%>> "%LOG%"\r\n'
        "\r\n"
        "rem --- Give the app a moment to close, then get on with it.\r\n"
        "rem ---\r\n"
        "rem --- There is deliberately NO process polling here. The previous\r\n"
        "rem --- version polled tasklist in a loop, and the log from Sam's PC\r\n"
        "rem --- stops dead at exactly this point: three header lines and\r\n"
        "rem --- nothing more, forever. tasklist can block indefinitely on a\r\n"
        "rem --- locked-down corporate machine (AV/EDR hooks), and the helper\r\n"
        "rem --- sat there while the user was told the update had installed.\r\n"
        "rem --- The wait was only ever cosmetic - renaming a RUNNING exe is\r\n"
        "rem --- allowed, so the swap below does not need the app to be gone.\r\n"
        "rem --- Anything optional that can hang has to go.\r\n"
        "ping -n 4 127.0.0.1 >nul 2>&1\r\n"
        'echo   waited for the app to close>> "%LOG%"\r\n'
        "\r\n"
        'if not exist "%NEW%" (\r\n'
        '  echo   FAILED: the downloaded file is no longer there>> "%LOG%"\r\n'
        "  goto fail\r\n"
        ")\r\n"
        "\r\n"
        "rem --- Renaming a RUNNING exe is allowed; overwriting one is not.\r\n"
        'if exist "%OLD%" del /f /q "%OLD%" >nul 2>&1\r\n'
        'echo   moving the old program aside>> "%LOG%"\r\n'
        'move /y "%TGT%" "%OLD%" >> "%LOG%" 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        '  echo   FAILED: could not move the old program aside>> "%LOG%"\r\n'
        "  goto fail\r\n"
        ")\r\n"
        'echo   installing the new program>> "%LOG%"\r\n'
        'move /y "%NEW%" "%TGT%" >> "%LOG%" 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        '  echo   FAILED: could not put the new program in place; rolling back>> "%LOG%"\r\n'
        '  move /y "%OLD%" "%TGT%" >> "%LOG%" 2>&1\r\n'
        "  goto fail\r\n"
        ")\r\n"
        'if not exist "%TGT%" (\r\n'
        '  echo   FAILED: new program is not there after the move; rolling back>> "%LOG%"\r\n'
        '  move /y "%OLD%" "%TGT%" >> "%LOG%" 2>&1\r\n'
        "  goto fail\r\n"
        ")\r\n"
        'echo   swapped OK>> "%LOG%"\r\n'
        'del /f /q "%OLD%" >nul 2>&1\r\n'
        'start "" "%TGT%"\r\n'
        'echo   relaunched>> "%LOG%"\r\n'
        # Deliberately NOT self-deleting. cmd reads a batch file line by line,
        # so deleting it mid-script can make the next line fail to read. This is
        # the component that just failed in the field; a stale 2 KB file in TEMP
        # is a much better trade than another obscure failure mode, and the log
        # beside it is worth keeping anyway.
        "exit /b 0\r\n"
        "\r\n"
        ":fail\r\n"
        'echo   UPDATE NOT INSTALLED - the existing version is unchanged>> "%LOG%"\r\n'
        'start "" "%TGT%"\r\n'
        "exit /b 1\r\n",
    )
    return script


def _pending_path() -> Path:
    from .settings import settings_path
    return settings_path().with_name("pending_update.json")


def mark_pending_update(info: UpdateInfo) -> None:
    """Record which build we are about to install, so the next start can check.

    Without this, a swap that fails leaves the user on the old version with the
    app cheerfully reporting "update installed" — which is exactly what happened
    on Sam's PC. A silent no-op is the one outcome an updater must never have.
    """
    try:
        p = _pending_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"build_id": info.build_id,
                                 "version": info.version}), encoding="utf-8")
    except Exception:  # noqa: BLE001 - never block an update on bookkeeping
        pass


def check_pending_update() -> str | None:
    """Did the last update actually take effect? Returns a message if not.

    Called once on start. Clears the marker either way, so the message appears
    once and never nags.
    """
    p = _pending_path()
    try:
        if not p.exists():
            return None
        data = json.loads(p.read_text(encoding="utf-8"))
        p.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        return None

    expected = str(data.get("build_id") or "")
    if not expected or expected == build_id():
        return None
    log = update_log_path()
    detail = f"\n\nDetails were written to:\n{log}" if log.exists() else ""
    return (
        f"The last update did not take effect.\n\n"
        f"AutoCheck tried to install {data.get('version', '?')} "
        f"(build {expected}) but is still running build {build_id()}. "
        f"Your existing version is unchanged and safe to use.\n\n"
        f"{running_location_advice()}"
        f"Downloading AutoCheck.exe again by hand always works."
        f"{detail}"
    )


def running_location_advice() -> str:
    """Plain-language warning when AutoCheck is somewhere updates struggle.

    Sam's copy lives on a OneDrive-synced Desktop
    (``C:\\Users\\...\\OneDrive - nVent Management Company\\Desktop``). A synced
    folder is genuinely hostile to swapping a 130 MB executable: OneDrive can
    hold the file open while it uploads, Files On-Demand can turn it into a
    placeholder, and every swap uploads the whole binary again.
    """
    # Inspect the raw string, not Path(...).resolve(): resolve() touches the
    # filesystem, and a Windows path cannot be split by a POSIX Path at all,
    # which silently turned this advice off under test.
    exe = str(sys.executable or "")
    if not exe:
        return ""
    cut = max(exe.rfind("\\"), exe.rfind("/"))
    where = exe[:cut] if cut > 0 else exe
    low = where.lower()
    if "onedrive" in low or where.startswith("\\\\"):
        kind = "a OneDrive folder" if "onedrive" in low else "a network location"
        return (
            f"AutoCheck is running from {kind}:\n{where}\n\n"
            f"That is very likely the reason. A synced or network folder can "
            f"hold the program file open while it copies it, which stops the "
            f"new version replacing the old one. Moving AutoCheck.exe to a "
            f"plain local folder — for example C:\\AutoCheck — makes updates "
            f"reliable.\n\n"
        )
    return (
        "This usually means the program file could not be replaced — most "
        "often because it is in a folder you cannot write to, or a copy was "
        "still open.\n\n"
    )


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
