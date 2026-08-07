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

import datetime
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
    # Published by CI in latest.json. Used to refuse a download the machine has
    # no room to unpack — a onefile build extracts itself on every start, and a
    # part-extracted build fails with a confusing missing-module error.
    size: int = 0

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
            size=int(data.get("size") or 0),
        )
    except Exception:  # noqa: BLE001 - offline is normal, not an error
        return None


_TMP_PREFIX = "autocheck-update-"


def _clear_old_downloads() -> None:
    """Delete temp folders left by previous download attempts.

    Each attempt lands ~130 MB in its own temp folder and nothing removed them.
    That matters precisely in the case this release is trying to head off: a user
    whose swap keeps failing (a OneDrive folder, say) retries several times and
    quietly loses a gigabyte of disk. Only our own prefix is touched, and a
    failure to tidy up must never stop an update.
    """
    try:
        for d in Path(tempfile.gettempdir()).glob(f"{_TMP_PREFIX}*"):
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)
    except Exception:  # noqa: BLE001 - housekeeping is never worth a failure
        pass


# A onefile build must UNPACK itself into %TEMP% before it can run, so the temp
# drive needs room for the download AND a full extraction, with headroom. ~3x.
_SPACE_FACTOR = 3


def _check_room_for(size: int, where: Path) -> None:
    """Refuse to start a download the machine has no room to finish.

    A PyInstaller onefile executable extracts its whole payload into %TEMP% on
    every start. If that extraction runs out of space it does NOT fail cleanly —
    it leaves some files missing, and Python then reports whichever module it
    happened to lose. On Sam's PC that surfaced as
    ``No module named 'pydantic_core._pydantic_core'`` from a binary whose
    archive demonstrably contains that module, plus PyInstaller failing to
    remove its own _MEI temp directory afterwards.

    Checking first turns "the update is mysteriously broken" into a sentence
    naming the drive and the shortfall.
    """
    if not size:
        return
    need = size * _SPACE_FACTOR
    try:
        free = shutil.disk_usage(where).free
    except Exception:  # noqa: BLE001 - never block an update on a failed probe
        return
    if free < need:
        raise RuntimeError(
            f"Not enough free space to install the update.\n\n"
            f"{where} has {free / 1e9:.1f} GB free; about "
            f"{need / 1e9:.1f} GB is needed (the update unpacks itself before "
            f"it can run).\n\n"
            f"Free up some space and try again. Deleting old "
            f"'autocheck-update-*' and '_MEI*' folders in your Temp folder is "
            f"usually enough."
        )


def download_update(info: UpdateInfo, dest_dir: str | Path | None = None) -> Path:
    """Download the new binary and verify its SHA256. Raises on mismatch."""
    if dest_dir is None:
        _clear_old_downloads()
        _check_room_for(info.size, Path(tempfile.gettempdir()))
    dest_dir = Path(dest_dir) if dest_dir else Path(tempfile.mkdtemp(prefix=_TMP_PREFIX))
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
        # "Failed its self-test" and "could not start at all" are different
        # problems with different fixes, and reporting the second as the first
        # sends the user hunting for a bad build. A missing module from a binary
        # whose archive contains it means the onefile extraction into %TEMP% did
        # not complete — out of disk space, or security software removing files
        # from the extraction folder.
        if "ModuleNotFoundError" in out or "Failed to execute script" in out:
            return False, (
                "the update could not start on this PC. It unpacks itself into "
                "your Temp folder to run, and that did not complete.\n\n"
                "Most often this is (a) not enough free disk space, or "
                "(b) security software removing files from the Temp folder. "
                "Clearing old 'autocheck-update-*' and '_MEI*' folders in Temp "
                "and trying again usually fixes it"
            )
        return False, f"the update failed its own self-test (exit {proc.returncode})"
    if "RESULT: OK" not in out:
        return False, "the update did not report a passing self-test"
    return True, out


UPDATE_LOG = "AutoCheck-update.log"


def update_log_path() -> Path:
    """Where the updater records what it did, step by step."""
    return Path(tempfile.gettempdir()) / UPDATE_LOG


def _pending_path() -> Path:
    from .settings import settings_path
    return settings_path().with_name("pending_update.json")


def mark_pending_update(info: UpdateInfo, staged: str | Path | None = None) -> None:
    """Record which build we are about to install, so the next start can check.

    Without this, a swap that fails leaves the user on the old version with the
    app cheerfully reporting "update installed" — which is exactly what happened
    on Sam's PC. A silent no-op is the one outcome an updater must never have.

    ``staged`` records that the verified download was parked next to the program
    for a manual rename. Without it the next start tells the user to download
    130 MB again over a shop connection while a checked copy is already sitting
    beside the exe — advice that is both wrong and expensive.
    """
    try:
        p = _pending_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {"build_id": info.build_id, "version": info.version}
        if staged:
            data["staged"] = str(staged)
        p.write_text(json.dumps(data), encoding="utf-8")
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

    head = (
        f"The last update did not take effect.\n\n"
        f"AutoCheck tried to install {data.get('version', '?')} "
        f"(build {expected}) but is still running build {build_id()}. "
        f"Your existing version is unchanged and safe to use.\n\n"
    )

    # If the download was parked beside the program, finishing is a rename.
    # Say THAT, rather than sending the user back for another 130 MB.
    staged = str(data.get("staged") or "")
    if staged and Path(staged).exists():
        current = Path(sys.executable).name if sys.executable else "AutoCheck.exe"
        return (
            f"{head}"
            f"The new version is already downloaded and checked. It is here:\n"
            f"{staged}\n\n"
            f"To finish: close AutoCheck, delete {current}, then rename "
            f"{Path(staged).name} to {current}.\n\n"
            f"{running_location_advice()}"
            f"{detail}"
        )

    return (
        f"{head}"
        f"{running_location_advice()}"
        f"Downloading AutoCheck.exe again by hand always works."
        f"{detail}"
    )


def hostile_location() -> tuple[str, str]:
    """Is AutoCheck running somewhere that fights the update swap?

    Returns ``(kind, folder)``, or ``("", "")`` when the location looks fine.
    ``kind`` is plain language for a shop floor, not a code.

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
        return "", ""
    cut = max(exe.rfind("\\"), exe.rfind("/"))
    where = exe[:cut] if cut > 0 else exe
    low = where.lower()
    if "onedrive" in low:
        return "a OneDrive folder", where
    if where.startswith("\\\\"):
        return "a network location", where
    return "", ""


def location_warning() -> str:
    """Forward-looking warning, shown BEFORE the user starts an update.

    The advice below was reactive: it appeared only once an update had already
    failed, by which point the user had spent a 130 MB download over a shop
    connection to be told their folder was the problem. AutoCheck knows the
    answer the moment it starts, and moving the file takes ten seconds — so say
    it while it still saves the trip. Empty string when the location is fine, so
    the ordinary case shows nothing at all.
    """
    kind, where = hostile_location()
    if not kind:
        return ""
    return (
        f"AutoCheck is running from {kind}, where updates often fail:\n"
        f"{where}\n\n"
        f"Move AutoCheck.exe to a plain local folder — for example "
        f"C:\\AutoCheck — before updating."
    )


def running_location_advice() -> str:
    """Plain-language explanation AFTER an update did not take effect."""
    kind, where = hostile_location()
    if kind:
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


def _is_windows() -> bool:
    """Platform check as a function so tests can fake it.

    Patching ``os.name`` itself is not an option: it is the same object pathlib
    uses to decide which Path flavour to build, and faking it globally breaks
    every subsequent path operation in the process.
    """
    return os.name == "nt"


def log_step(msg: str) -> None:
    """Append one line to the update log. Never raises."""
    try:
        with open(update_log_path(), "a", encoding="utf-8",
                  errors="replace") as fh:
            fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}\n")
    except Exception:  # noqa: BLE001 - diagnostics must never break the update
        pass


# Set by apply_update; acted on by finish_update() once the window has closed.
_relaunch_after_exit: Path | None = None


def _swap_in_place(new_binary: Path, target: Path) -> None:
    """Move the running exe aside and put the new one in its place.

    **This is done here, in Python, and NOT by a detached .cmd helper.** Two
    field failures killed that approach: the helper's log stopped after its
    header both times, and a batch file spawned into TEMP is subject to things
    this process cannot see or control (a blocking ``tasklist`` under EDR,
    policy on running scripts from TEMP, the console-less environment). Every
    step it performed can be done directly, where a failure is an exception with
    a real message instead of silence.

    The one Windows rule that makes this possible: **a running .exe cannot be
    overwritten, but it CAN be renamed.** So the old file is moved aside first,
    which frees its name for the new one. No waiting for the process to exit,
    because nothing here requires it.
    """
    old = target.with_name(target.name + ".old")
    if old.exists():
        try:
            old.unlink()
        except OSError:
            old = target.with_name(f"{target.name}.{os.getpid()}.old")

    log_step(f"moving the running program aside -> {old.name}")
    os.replace(target, old)          # allowed even though target is running
    try:
        log_step("installing the new program")
        shutil.move(str(new_binary), str(target))
    except Exception:
        log_step("FAILED to install; rolling back")
        try:
            os.replace(old, target)
        except Exception as rollback_error:  # noqa: BLE001
            # The one genuinely catastrophic outcome: the program has been
            # renamed out of the way and the new one could not take its place,
            # so there is now NO AutoCheck.exe. Never let this surface as the
            # generic "update failed" — the user has to be told exactly which
            # file to rename back, or the tool is simply gone.
            log_step(f"ROLLBACK FAILED: {rollback_error}")
            raise RuntimeError(
                f"AutoCheck could not install the update AND could not put the "
                f"original program back.\n\n"
                f"Your original program is safe, but it has been renamed. To "
                f"restore it, rename:\n  {old}\nback to:\n  {target}\n\n"
                f"(Rollback error: {rollback_error})"
            ) from rollback_error
        raise
    log_step("swapped OK")


def apply_update(new_binary: Path, target: Path | None = None) -> None:
    """Replace the running executable with ``new_binary``.

    The relaunch is deferred to :func:`finish_update`, so the new copy starts
    only after this window has closed rather than alongside it. Raises with a
    plain-language message if the swap could not be done.
    """
    target = Path(target) if target else Path(sys.executable).resolve()
    new_binary = Path(new_binary)

    log_step(f"update requested: {new_binary} -> {target}")

    if not new_binary.is_file():
        raise FileNotFoundError(
            f"The downloaded update is no longer at {new_binary}.")
    if not os.access(target.parent, os.W_OK):
        raise PermissionError(
            f"AutoCheck cannot update itself because {target.parent} is not "
            "writable. Copy the new version over manually, or install it "
            "somewhere you can write to."
        )

    if _is_windows():
        _swap_in_place(new_binary, target)
        global _relaunch_after_exit
        _relaunch_after_exit = target
    else:
        shutil.move(str(new_binary), str(target))
        target.chmod(0o755)


def finish_update() -> None:
    """Start the new version. Call AFTER the window has closed.

    Deferring the relaunch until the main loop has ended avoids two AutoCheck
    windows being open at once, which is what starting it during the swap would
    do now that the swap happens in-process.
    """
    target = _relaunch_after_exit
    if target is None:
        return
    try:
        # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP so it outlives us.
        subprocess.Popen([str(target)], creationflags=0x00000008 | 0x00000200,
                         close_fds=True, cwd=str(target.parent))
        log_step("relaunched")
    except Exception as e:  # noqa: BLE001
        log_step(f"could not relaunch ({type(e).__name__}: {e})")


def stage_beside_current(new_binary: Path, target: Path | None = None) -> Path | None:
    """Put a downloaded update where the user can install it by hand.

    The swap can fail for reasons AutoCheck cannot fix from inside a locked-down
    or cloud-synced folder. When it does, the user must not be left with nothing:
    the verified download is parked next to the current program as
    ``AutoCheck-new.exe`` so replacing it is a rename, not another download of
    130 MB. Returns the path, or None if nowhere was writable.
    """
    target = Path(target) if target else Path(sys.executable).resolve()
    candidates = [target.with_name(f"{target.stem}-new{target.suffix}")]
    desktop = Path.home() / "Desktop"
    if desktop.is_dir():
        candidates.append(desktop / f"{target.stem}-new{target.suffix}")
    candidates.append(Path.home() / f"{target.stem}-new{target.suffix}")

    for dest in candidates:
        try:
            shutil.copy2(str(new_binary), str(dest))
            log_step(f"staged the new version at {dest}")
            return dest
        except Exception as e:  # noqa: BLE001 - try the next location
            log_step(f"could not stage at {dest} ({type(e).__name__}: {e})")
    return None


def cleanup_old_binary(target: Path | None = None) -> None:
    """Delete the ``.old`` file a previous update left behind. Never raises."""
    try:
        target = Path(target) if target else Path(sys.executable).resolve()
        for leftover in target.parent.glob(target.name + "*.old"):
            try:
                leftover.unlink()
                log_step(f"cleaned up {leftover.name}")
            except OSError:
                pass
    except Exception:  # noqa: BLE001
        pass


def current_label() -> str:
    i = build_info()
    return f"{i.get('version')} (build {i.get('build_id')})"
