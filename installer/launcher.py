"""Entry point for the packaged (PyInstaller) AutoCheck application.

A frozen app differs from a normal install in two ways that matter here:

  1. Bundled files live in a temporary extraction directory (``sys._MEIPASS``),
     not next to the source. The rule YAMLs and any embedded Tesseract have to be
     located there.
  2. There is no console. An exception during startup would otherwise vanish and
     the user would see the app simply fail to open, so startup is wrapped and
     any failure is shown in a dialog.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _bundle_dir() -> Path | None:
    """The PyInstaller extraction directory, or None when running from source."""
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return None


def _wire_tesseract(bundle: Path) -> None:
    """Point pytesseract at an embedded Tesseract, if this build has one.

    Without this, a bundled OCR engine is present but unused and vector-only
    drawings still cannot be read.
    """
    tess_dir = bundle / "tesseract"
    exe = tess_dir / ("tesseract.exe" if os.name == "nt" else "tesseract")
    if not exe.is_file():
        return
    try:
        import pytesseract
        pytesseract.pytesseract.tesseract_cmd = str(exe)
    except Exception:  # noqa: BLE001 - OCR is optional; never block startup
        return
    tessdata = tess_dir / "tessdata"
    if tessdata.is_dir():
        os.environ.setdefault("TESSDATA_PREFIX", str(tessdata))
    # Make sure the DLLs shipped beside it are findable on Windows.
    os.environ["PATH"] = str(tess_dir) + os.pathsep + os.environ.get("PATH", "")


def _wire_rules(bundle: Path) -> None:
    """Make sure the rule definitions are found inside the bundle.

    The loader looks next to its own module, which normally resolves correctly
    inside the extraction directory. This is a belt-and-braces fallback: a build
    that silently shipped no rules would check nothing and report everything as
    passing, which is the worst possible failure for this tool.
    """
    from autocheck.rules import loader
    if loader.DEFS_DIR.is_dir() and any(loader.DEFS_DIR.glob("*.yaml")):
        return
    candidate = bundle / "autocheck" / "rules" / "defs"
    if candidate.is_dir():
        loader.DEFS_DIR = candidate


def _ensure_console() -> None:
    """Give a windowed build somewhere to print.

    A GUI-subsystem executable (``console=False``) starts with NO stdout at all:
    ``sys.stdout`` is None and the first print() raises. That made --selftest exit
    non-zero having produced not one line of output. On Windows, attach to the
    console of whoever launched us (CI, the installer, a command prompt) so the
    report is actually visible; fall back to a null sink rather than crashing.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.AttachConsole(-1)  # ATTACH_PARENT_PROCESS
        except Exception:  # noqa: BLE001
            pass
    for name in ("stdout", "stderr"):
        if getattr(sys, name, None) is None:
            stream = None
            for target in (("CONOUT$",) if os.name == "nt" else ()) + (os.devnull,):
                try:
                    # encoding + errors are BOTH deliberate. The self-test prints
                    # rule messages, which contain em dashes; a cp1252 console
                    # stream would raise on the first one and kill the report -
                    # the exact "self-test produced zero output" failure from CI
                    # run #1. errors="replace" means a character we cannot render
                    # costs one "?", never the verdict.
                    stream = open(target, "w", buffering=1,
                                  encoding="utf-8", errors="replace")
                    break
                except Exception:  # noqa: BLE001
                    continue
            setattr(sys, name, stream)


def _selftest() -> int:
    """Prove this build actually works. Used by the installer and by CI.

    Checks the things packaging silently breaks: the rule set, the PDF engine,
    the OCR engine, and the Tk toolkit. Writes a report and returns an exit code.
    The report also goes to a file, because a windowed build's console output can
    be lost depending on how it was launched.
    """
    _ensure_console()

    lines: list[str] = []

    def say(msg: str = "") -> None:
        lines.append(msg)
        try:
            print(msg)
        except Exception:  # noqa: BLE001 - never let reporting kill the check
            pass

    ok = True
    say("AutoCheck self-test")
    say("=" * 46)
    try:
        from autocheck.version import version_string
        say(f"version          : {version_string()}")
    except Exception as e:  # noqa: BLE001
        say(f"version          : unknown ({e})")
    say(f"frozen           : {getattr(sys, 'frozen', False)}")

    # Tracked separately from `ok`: the checking engine works (or not)
    # independently of whether a window can be opened.
    core_ok = True

    try:
        from autocheck.rules.loader import load_rules, DEFS_DIR
        rules = load_rules()
        say(f"rules            : {len(rules)} loaded from {DEFS_DIR}")
        if not rules:
            say("  FAIL: no rules — every drawing would report as clean.")
            ok = core_ok = False
    except Exception as e:  # noqa: BLE001
        say(f"  FAIL: rules could not load: {e}")
        ok = core_ok = False

    try:
        import fitz
        say(f"PDF engine       : PyMuPDF {getattr(fitz, '__version__', '?')}")
    except Exception as e:  # noqa: BLE001
        say(f"  FAIL: PyMuPDF unavailable: {e}")
        ok = core_ok = False

    try:
        import pytesseract
        ver = pytesseract.get_tesseract_version()
        say(f"OCR engine       : Tesseract {ver}")
    except Exception as e:  # noqa: BLE001
        # Not fatal, but vector-only drawings cannot be read without it.
        say(f"OCR engine       : NOT AVAILABLE ({type(e).__name__})")
        say("  WARNING: drawings whose text is drawn as line geometry cannot")
        say("  be read. Those sheets will report NEEDS REVIEW, not checked.")

    try:
        import tkinter
        say(f"window toolkit   : Tk {tkinter.TkVersion}")
    except Exception as e:  # noqa: BLE001
        say(f"  FAIL: Tkinter unavailable, the window cannot open: {e}")
        ok = False

    # If given a drawing (or folder), run a real end-to-end check. Loading the
    # libraries is not the same as proving extraction, rule evaluation and
    # annotation writing all work inside a frozen build.
    # Runs on core_ok, not ok: checking drawings does not need a window, so a
    # missing Tk must not hide whether the engine itself works.
    args = [a for a in sys.argv[1:] if a != "--selftest"]
    if core_ok and args:
        import tempfile
        target = args[0]
        job = args[1] if len(args) > 1 else None
        say(f"\nend-to-end check : {target}")
        try:
            from autocheck.pipeline import run_check
            with tempfile.TemporaryDirectory() as td:
                res = run_check(target, "ST", job, td)
                if not res.files:
                    say("  FAIL: no drawings were found to check.")
                    ok = False
                for f in res.files:
                    if f.error:
                        say(f"  FAIL: {f.source.name}: {f.error}")
                        ok = False
                    else:
                        say(f"  {f.label:14} {f.source.name} "
                              f"(errors={f.b_count}, review={f.review_count})")
                        if f.output and not f.output.exists():
                            say("  FAIL: marked-up copy was not written.")
                            ok = False
        except Exception as e:  # noqa: BLE001
            say(f"  FAIL: {type(e).__name__}: {e}")
            ok = False

    say("=" * 46)
    say("RESULT: " + ("OK" if ok else "FAILED"))

    # Also leave the report on disk: a windowed build's console output can be
    # lost depending on how it was launched, and an installer that cannot show
    # the reason for a failure is not much use.
    try:
        import tempfile
        report = Path(tempfile.gettempdir()) / "AutoCheck-selftest.txt"
        report.write_text("\n".join(lines), encoding="utf-8")
        try:
            print(f"(report written to {report})")
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass

    return 0 if ok else 1


def main() -> None:
    bundle = _bundle_dir()
    if bundle is not None:
        _wire_tesseract(bundle)
        _wire_rules(bundle)

    if "--selftest" in sys.argv[1:]:
        raise SystemExit(_selftest())

    try:
        # Refuse to start with no rules rather than pass everything as clean.
        from autocheck.rules.loader import load_rules
        if not load_rules():
            raise RuntimeError(
                "No checking rules were found inside this build. "
                "AutoCheck would report every drawing as clean, so it will not "
                "start. Please reinstall."
            )

        from autocheck.gui import main as gui_main
        gui_main()
    except Exception as e:  # noqa: BLE001
        # No console in a windowed build: show the reason instead of vanishing.
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror("AutoCheck could not start",
                                 f"{type(e).__name__}: {e}")
            root.destroy()
        except Exception:  # noqa: BLE001
            print(f"AutoCheck could not start: {type(e).__name__}: {e}",
                  file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
