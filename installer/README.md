# Installing AutoCheck

AutoCheck checks AutoCAD-exported PDF drawings for BOM and title-block errors and
writes a marked-up copy of each drawing. This folder installs it and puts a
shortcut on your Desktop.

---

## Windows — recommended: the portable build

This is the easy way. `AutoCheck.exe` already contains Python, the PDF engine and
the OCR engine, so there is **nothing to install**: no Python, no internet, no
PATH changes, **no Administrator rights**.

1. Get `AutoCheck.exe` (see *Where to get AutoCheck.exe* below).
2. Put it in a folder with `Install AutoCheck (portable).bat`.
3. **Double-click `Install AutoCheck (portable).bat`.**
4. **If Windows shows a blue "Windows protected your PC" box**, click
   **More info** → **Run anyway**. This is expected for any downloaded file that
   is not code-signed. (To avoid it: right-click the `.bat`, the `.ps1` and
   `AutoCheck.exe` → **Properties** → tick **Unblock** → OK, before running.)
5. Look for the **AutoCheck** icon on your Desktop.

It copies the program to `%LOCALAPPDATA%\AutoCheck`, copies the sample job files
beside it, **runs a self-test to prove the copy actually works**, and makes the
shortcut. Takes seconds.

> You can also just double-click `AutoCheck.exe` and run it from anywhere — it is
> genuinely portable (a USB stick works). The installer only exists to put it in
> a tidy place and give you a Desktop icon.

### Where to get AutoCheck.exe

* **From CI (recommended):** the GitHub Actions workflow *Build Windows
  executable* builds and self-tests it on a real Windows machine. Open the latest
  run and download the `AutoCheck-windows` artifact.
* **Build it yourself** on a Windows PC with Python installed:
  ```powershell
  powershell -ExecutionPolicy Bypass -File installer\build-exe.ps1
  ```
  It embeds Tesseract automatically if it finds it, self-tests the result, and
  refuses to finish if the build cannot check a drawing.

---

## Windows — alternative: install from source

Use this only if you cannot get the `.exe`. It needs to install Python and
Tesseract on the PC, which is where most problems come from.

1. Copy this whole project folder onto the PC.
2. Open the `installer` folder.
3. **Double-click `Install AutoCheck.bat`.**
4. Accept the SmartScreen prompt as described above.
5. Wait. The first install can take a few minutes.
6. Look for the **AutoCheck** icon on your Desktop.

The installer will, only if something is missing:

| Prerequisite | What the installer does |
|---|---|
| Python 3.11+ | installs it with `winget` |
| Tkinter (the window) | comes with Python; the installer verifies it |
| Tesseract OCR | installs it with `winget` |
| AutoCheck + its libraries | installs into a private folder so nothing else on the PC is touched |
| Desktop shortcut | creates `AutoCheck.lnk` pointing at the window |

Everything lands in `%LOCALAPPDATA%\AutoCheck`.

**About Administrator rights:** AutoCheck itself installs entirely per-user and
needs none. However, if **Python** or **Tesseract** are missing, installing those
may prompt for an administrator — Tesseract's normal location is Program Files.
The installer tries a per-user Tesseract install first to avoid the prompt. If it
cannot install Tesseract, it warns you and carries on (see below).

### If it fails

* **"Python 3.11+ is required and winget is not available"** — install Python from
  <https://www.python.org/downloads/>, tick **Add python.exe to PATH**, then run
  the installer again.
* **"Python was installed but is not on PATH yet"** — close the window, open a new
  one, run the installer again.
* **"This Python has no Tkinter"** — reinstall Python from python.org using the
  default options.
* **Tesseract warning** — AutoCheck still installs and runs, but drawings whose
  text is drawn as line geometry cannot be read. Those sheets come back as
  **NEEDS REVIEW** instead of being checked. Install Tesseract from
  <https://github.com/UB-Mannheim/tesseract/wiki> and they will be read.

---

## Linux / macOS

```bash
bash installer/install.sh
```

Same steps: checks Python 3.11+ with Tkinter, installs Tesseract via
`apt`/`dnf`/`brew`, installs AutoCheck into `~/.local/share/autocheck`, and writes
`~/Desktop/AutoCheck.desktop`. It also links `autocheck` into `~/.local/bin`.

---

## Using it

Double-click the Desktop shortcut. In the window:

1. **Drawings** — pick a PDF, a folder of PDFs, or a ZIP.
2. **Your initials** — required. These go on the stamp and the output file name.
3. **Job file** — the small `.yaml` for the job being checked (samples are copied
   to `jobs\` next to the install). It tells AutoCheck the job number, customer
   and P.O. to validate against. Without it, job checks report **NEEDS REVIEW**
   rather than passing.
4. **Save results to** — defaults to `Desktop\AutoCheck Results`.
5. Press **Check Drawings**.

Results appear per drawing:

| Result | Meaning |
|---|---|
| **CLEAN** (green) | Every check ran and passed. Output stamped `checked by <INITIALS>`. |
| **ERRORS FOUND** (red) | Real errors. Output stamped `COMMENTS by <INITIALS>`, with red boxes and notes on the page. |
| **NEEDS REVIEW** (amber) | AutoCheck could **not** confidently check this sheet — check it by hand. **This is not a pass.** |

Originals are never modified. Everything is written to the results folder.

### Editing a job file

A job file is plain text — open it in Notepad:

```yaml
job_number: "8601"
customer: "CAPE ELECTRIC"
project_name: "FRANKLIN FARMS 2"
customer_po: "S203726167"
drawing_number_pattern: '^8601-\d{3}-?[A-Z0-9]{1,3}$'
```

Copy it, change the values, save it as `job<number>.yaml` for the next job.

---

## Uninstalling

* **Windows** — delete `%LOCALAPPDATA%\AutoCheck` and the Desktop shortcut.
* **Linux/macOS** — delete `~/.local/share/autocheck`, `~/Desktop/AutoCheck.desktop`
  and `~/.local/bin/autocheck`.

Nothing else on the machine is changed (Python and Tesseract, if the installer
added them, remain — they are ordinary applications).
