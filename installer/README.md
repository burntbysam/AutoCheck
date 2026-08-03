# Installing AutoCheck

AutoCheck checks AutoCAD-exported PDF drawings for BOM and title-block errors and
writes a marked-up copy of each drawing. This folder installs it and puts a
shortcut on your Desktop.

---

## Windows — just download one file

**Download `AutoCheck.exe` and run it. That is the whole thing.**

> **https://github.com/burntbysam/AutoCheck/releases/download/windows-latest-build/AutoCheck.exe**
>
> (or go to **https://github.com/burntbysam/AutoCheck/releases** and pick
> `AutoCheck.exe` from the newest release)

Nothing else is needed beside it. Python, the PDF engine and the OCR engine are
all *inside* the file. No installation, no internet, no PATH changes, **no
Administrator rights**, and **no separate job file** — you type the job details
into the window.

1. Download `AutoCheck.exe` and put it anywhere you like (Desktop, a network
   folder, a USB stick — it is genuinely portable).
2. Double-click it.
3. **If Windows shows a blue "Windows protected your PC" box**, click
   **More info** → **Run anyway**. This is expected for any downloaded program
   that is not code-signed. (To stop it asking: right-click `AutoCheck.exe` →
   **Properties** → tick **Unblock** → OK.)
4. Fill in your initials and the job number, pick your drawings, press
   **Check Drawings**.

To check the file is sound at any time, run `AutoCheck.exe --selftest` — it
reports its version, rule count, PDF engine, OCR engine and window toolkit, and
checks a drawing end to end.

### Staying up to date

AutoCheck checks for a newer version when it opens. If one exists, a line appears
at the top of the window: **"A newer version is available"** with an **Update
now** button. One click downloads it and restarts.

You are never forced to update, and nothing happens without you clicking. If the
PC is offline, or cannot reach GitHub, nothing appears at all — no errors, no
nagging.

**An update is only installed if it proves itself first.** The download must
match the checksum published with the release, *and* the new file must pass its
own self-test before it is allowed to replace the working copy. If either check
fails, the update is discarded and your current version is left untouched. This
matters: a broken build could otherwise report every drawing as CLEAN.

**Where you keep AutoCheck.exe matters for updates.** Put it in a plain local
folder — `C:\AutoCheck` is ideal. Updating replaces the program file, and a
**OneDrive-synced folder (including a synced Desktop) can hold that file open
while it uploads it**, which stops the new version going in. AutoCheck detects
this and says so if an update fails, but a local folder avoids it entirely.
Network drives have the same problem.

**Pointing updates at a network share** (no GitHub access needed on the floor):
put `AutoCheck.exe` and a `latest.json` on a share and set an environment
variable:

```
AUTOCHECK_UPDATE_URL=\\server\share\autocheck\latest.json
```

To turn updates off entirely, set that variable to an empty value.

### Optional: a Desktop shortcut

If you want it installed tidily with a Desktop icon, put `AutoCheck.exe` in a
folder together with `Install AutoCheck (portable).bat` and double-click that
instead. It copies the program to `%LOCALAPPDATA%\AutoCheck`, **self-tests the
installed copy**, and creates the shortcut. Still no admin rights.

### Building it yourself

On a Windows PC with Python installed:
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
3. **This job** — type the **job number** (and customer / project / P.O. if you
   want them recorded). The job number is what the foreign-job checks compare
   against; leave it blank and those checks report **NEEDS REVIEW** instead of
   passing. AutoCheck remembers what you typed for next time.
4. **Save results to** — defaults to `Desktop\AutoCheck Results`.
5. Press **Check Drawings**.

Results appear per drawing:

| Result | Meaning |
|---|---|
| **CLEAN** (green) | Every check ran and passed. Output stamped `checked by <INITIALS>`. |
| **ERRORS FOUND** (red) | Real errors. Output stamped `COMMENTS by <INITIALS>`, with red boxes and notes on the page. |
| **NEEDS REVIEW** (amber) | AutoCheck could **not** confidently check this sheet — check it by hand. **This is not a pass.** |

Originals are never modified. Everything is written to the results folder.

### Job files (optional)

You never need one — the job details are typed into the window. But if you want
to hand the same settings to someone else, or keep one file per job, use
**Save job file…** in the window. **Open job file…** fills the boxes back in.

A job file is plain text and can also be edited in Notepad:

```yaml
job_number: "8601"
customer: "CAPE ELECTRIC"
project_name: "FRANKLIN FARMS 2"
customer_po: "S203726167"
```

The command-line version still takes one with `--job job8601.yaml`.

---

## Uninstalling

* **Windows** — delete `%LOCALAPPDATA%\AutoCheck` and the Desktop shortcut.
* **Linux/macOS** — delete `~/.local/share/autocheck`, `~/Desktop/AutoCheck.desktop`
  and `~/.local/bin/autocheck`.

Nothing else on the machine is changed (Python and Tesseract, if the installer
added them, remain — they are ordinary applications).
