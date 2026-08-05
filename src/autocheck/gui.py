"""AutoCheck desktop UI.

Built with Tkinter on purpose: it ships with Python on Windows, so the installer
does not have to fetch a UI toolkit. Everything the CLI does, this does, through
the same ``pipeline.run_check`` — the two front ends cannot drift apart.

Design rules (shop floor, zero training):
  * Plain language: "CLEAN" / "ERRORS FOUND" / "NEEDS REVIEW", never rule ids.
  * NEEDS REVIEW is shown as loudly as an error — amber, never green, and the
    headline says the batch is not clean. A drawing we could not read must never
    look approved.
  * The window never freezes: the run happens on a worker thread.
  * Initials are required; Check stays disabled until they are entered.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .models import Status
from .pipeline import RunResult, run_check
from .settings import load_settings, save_settings
from .updater import (apply_update, check_for_update, check_pending_update,
                      cleanup_old_binary, download_update, finish_update,
                      location_warning, mark_pending_update,
                      stage_beside_current, verify_update)
from .version import version_string

APP_TITLE = "AutoCheck — Drawing QC"

# Status colours. Amber for NEEDS REVIEW: not a pass, not a hard error.
COL_CLEAN = "#1a7f37"
COL_FAIL = "#c00000"
COL_REVIEW = "#b06000"
COL_MUTED = "#555555"


def _default_out_dir() -> Path:
    desktop = Path.home() / "Desktop"
    base = desktop if desktop.is_dir() else Path.home()
    return base / "AutoCheck Results"


def _open_folder(path: Path) -> None:
    """Reveal a folder in the platform file manager."""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # noqa: S606  (Windows only)
        elif sys.platform == "darwin":
            subprocess.run(["open", str(path)], check=False)
        else:
            subprocess.run(["xdg-open", str(path)], check=False)
    except Exception as e:  # noqa: BLE001
        messagebox.showwarning("Could not open folder", f"{path}\n\n{e}")


class AutoCheckApp(ttk.Frame):
    def __init__(self, master: tk.Tk):
        super().__init__(master, padding=14)
        self.master.title(APP_TITLE)
        self.master.minsize(1020, 680)
        self.grid(sticky="nsew")
        master.columnconfigure(0, weight=1)
        master.rowconfigure(0, weight=1)

        # Remember what was typed last time so a repeat job is one click.
        saved = load_settings()

        self.var_source = tk.StringVar()
        self.var_initials = tk.StringVar(value=saved.get("initials", ""))
        self.var_out = tk.StringVar(value=saved.get("out_dir") or str(_default_out_dir()))
        self.var_flatten = tk.BooleanVar(value=False)
        self.var_status = tk.StringVar(value="Choose drawings and enter your initials to begin.")

        # Job details live in the window, not in a file the user has to find.
        self.var_job_number = tk.StringVar(value=saved.get("job_number", ""))
        self.var_customer = tk.StringVar(value=saved.get("customer", ""))
        self.var_project = tk.StringVar(value=saved.get("project_name", ""))
        self.var_po = tk.StringVar(value=saved.get("customer_po", ""))

        self._queue: queue.Queue = queue.Queue()
        self._result: RunResult | None = None
        self._running = False

        self._update_info = None
        self._updating = False
        # True only for the few moments the program file is being replaced.
        self._swapping = False

        self._build()
        self.var_initials.trace_add("write", lambda *_: self._refresh_run_button())
        self.var_source.trace_add("write", lambda *_: self._refresh_run_button())
        self._refresh_run_button()
        self.after(120, self._drain_queue)
        # If we told the user we were installing an update last time, prove it
        # took. A silent no-op left Sam on the old build believing otherwise.
        self.after(400, self._report_failed_update)
        # Tidy up the previous executable a successful update left beside us.
        cleanup_old_binary()
        # Look for a newer build in the background. Never blocks the window and
        # stays silent if there is no network or no update source.
        threading.Thread(target=self._check_update, daemon=True).start()

    def _report_failed_update(self) -> None:
        try:
            msg = check_pending_update()
        except Exception:  # noqa: BLE001 - never stop the window opening
            return
        if msg:
            messagebox.showwarning("Update did not install", msg)

    # ------------------------------------------------------------------ build
    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        row = 0

        head = ttk.Label(self, text="AutoCheck", font=("Segoe UI", 20, "bold"))
        head.grid(row=row, column=0, sticky="w")
        row += 1
        ttk.Label(self, text="Checks AutoCAD drawings for BOM and title-block errors, "
                             "then writes a marked-up copy.",
                  foreground=COL_MUTED).grid(row=row, column=0, sticky="w", pady=(0, 2))
        row += 1
        ttk.Label(self, text=f"Version {version_string()}",
                  foreground=COL_MUTED).grid(row=row, column=0, sticky="w", pady=(0, 10))
        row += 1

        # Update banner. Hidden until a newer build is actually found, so a PC
        # with no network never sees anything.
        self.update_bar = ttk.Frame(self)
        self.update_bar.grid(row=row, column=0, sticky="ew")
        self.update_bar.grid_remove()
        self.lbl_update = ttk.Label(self.update_bar, text="", foreground=COL_REVIEW,
                                    font=("Segoe UI", 10, "bold"))
        self.lbl_update.grid(row=0, column=0, sticky="w")
        self.btn_update = ttk.Button(self.update_bar, text="Update now",
                                     command=self._start_update)
        self.btn_update.grid(row=0, column=1, padx=8)
        ttk.Button(self.update_bar, text="Not now",
                   command=lambda: self.update_bar.grid_remove()).grid(row=0, column=2)
        # Warn about a hostile folder BEFORE the download, not after the swap
        # fails. Blank and invisible unless the location is genuinely a problem.
        self.lbl_update_where = ttk.Label(self.update_bar, text="",
                                          foreground=COL_REVIEW, justify="left")
        self.lbl_update_where.grid(row=1, column=0, columnspan=3, sticky="w",
                                   pady=(4, 0))
        self.lbl_update_where.grid_remove()
        row += 1

        # ---- Inputs
        box = ttk.LabelFrame(self, text=" What to check ", padding=12)
        box.grid(row=row, column=0, sticky="ew")
        box.columnconfigure(1, weight=1)
        row += 1

        ttk.Label(box, text="Drawings:").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(box, textvariable=self.var_source).grid(row=0, column=1, sticky="ew", padx=8)
        btns = ttk.Frame(box)
        btns.grid(row=0, column=2, sticky="e")
        ttk.Button(btns, text="Pick files…", command=self._pick_files).grid(row=0, column=0)
        ttk.Button(btns, text="Pick folder…", command=self._pick_folder).grid(row=0, column=1, padx=4)

        ttk.Label(box, text="Your initials:").grid(row=1, column=0, sticky="w", pady=4)
        ini = ttk.Entry(box, textvariable=self.var_initials, width=10)
        ini.grid(row=1, column=1, sticky="w", padx=8)
        ttk.Label(box, text="Required — goes on the stamp and the file name.",
                  foreground=COL_MUTED).grid(row=1, column=2, sticky="w")

        ttk.Label(box, text="Save results to:").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Entry(box, textvariable=self.var_out).grid(row=2, column=1, sticky="ew", padx=8)
        ttk.Button(box, text="Change…", command=self._pick_out).grid(row=2, column=2, sticky="e")

        ttk.Checkbutton(box, text="Flatten markups (for archive copies — comments can no longer be replied to)",
                        variable=self.var_flatten).grid(row=3, column=1, sticky="w", padx=8, pady=(6, 0))

        # ---- Job details, typed in here. No file needed: the program is one
        # self-contained executable and must work on its own.
        jb = ttk.LabelFrame(self, text=" This job (what the drawings are checked against) ",
                            padding=12)
        jb.grid(row=row, column=0, sticky="ew", pady=(10, 0))
        jb.columnconfigure(1, weight=1)
        jb.columnconfigure(3, weight=1)
        row += 1

        ttk.Label(jb, text="Job number:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Entry(jb, textvariable=self.var_job_number, width=14).grid(row=0, column=1, sticky="w", padx=8)
        ttk.Label(jb, text="Customer:").grid(row=0, column=2, sticky="e", pady=3)
        ttk.Entry(jb, textvariable=self.var_customer).grid(row=0, column=3, sticky="ew", padx=8)

        ttk.Label(jb, text="Project:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(jb, textvariable=self.var_project).grid(row=1, column=1, sticky="ew", padx=8)
        ttk.Label(jb, text="Customer P.O.:").grid(row=1, column=2, sticky="e", pady=3)
        ttk.Entry(jb, textvariable=self.var_po).grid(row=1, column=3, sticky="ew", padx=8)

        hint = ttk.Label(jb, text="The job number is what foreign-job checks compare against. "
                                  "Leave it blank and those checks report NEEDS REVIEW.",
                         foreground=COL_MUTED)
        hint.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        jf = ttk.Frame(jb)
        jf.grid(row=2, column=3, sticky="e", pady=(6, 0))
        ttk.Button(jf, text="Open job file…", command=self._pick_job).grid(row=0, column=0)
        ttk.Button(jf, text="Save job file…", command=self._save_job).grid(row=0, column=1, padx=4)

        # ---- Action
        act = ttk.Frame(self)
        act.grid(row=row, column=0, sticky="ew", pady=12)
        act.columnconfigure(1, weight=1)
        row += 1
        self.btn_run = ttk.Button(act, text="Check Drawings", command=self._start_run)
        self.btn_run.grid(row=0, column=0)
        self.progress = ttk.Progressbar(act, mode="determinate")
        self.progress.grid(row=0, column=1, sticky="ew", padx=12)
        self.btn_open = ttk.Button(act, text="Open results folder",
                                   command=self._open_results, state="disabled")
        self.btn_open.grid(row=0, column=2)

        self.lbl_status = ttk.Label(self, textvariable=self.var_status, font=("Segoe UI", 11, "bold"))
        self.lbl_status.grid(row=row, column=0, sticky="w")
        row += 1

        # ---- Results
        res = ttk.LabelFrame(self, text=" Results ", padding=8)
        res.grid(row=row, column=0, sticky="nsew", pady=(10, 0))
        self.rowconfigure(row, weight=3)
        res.columnconfigure(0, weight=1)
        res.rowconfigure(0, weight=1)
        row += 1

        cols = ("result", "drawing", "errors", "review", "output", "note")
        self.tree = ttk.Treeview(res, columns=cols, show="headings", height=8)
        for c, txt, w in (("result", "Result", 115), ("drawing", "Drawing", 235),
                          ("errors", "Errors", 55), ("review", "Needs review", 95),
                          ("output", "Marked-up copy", 235), ("note", "Check by hand", 215)):
            self.tree.heading(c, text=txt)
            self.tree.column(c, width=w, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(res, orient="vertical", command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.tag_configure("clean", foreground=COL_CLEAN)
        self.tree.tag_configure("fail", foreground=COL_FAIL)
        self.tree.tag_configure("review", foreground=COL_REVIEW)
        self.tree.bind("<Double-1>", self._open_selected)

        # ---- Summary
        sm = ttk.LabelFrame(self, text=" Run summary ", padding=8)
        sm.grid(row=row, column=0, sticky="nsew", pady=(10, 0))
        self.rowconfigure(row, weight=2)
        sm.columnconfigure(0, weight=1)
        sm.rowconfigure(0, weight=1)
        self.txt = tk.Text(sm, height=10, wrap="word", font=("Consolas", 9))
        self.txt.grid(row=0, column=0, sticky="nsew")
        sb2 = ttk.Scrollbar(sm, orient="vertical", command=self.txt.yview)
        sb2.grid(row=0, column=1, sticky="ns")
        self.txt.configure(yscrollcommand=sb2.set, state="disabled")

    # ----------------------------------------------------------------- pickers
    def _pick_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="Choose drawings",
            filetypes=[("Drawings and archives", "*.pdf *.zip"), ("PDF", "*.pdf"),
                       ("ZIP", "*.zip"), ("All files", "*.*")])
        if paths:
            # run_check takes one path; a multi-pick of files in one folder is
            # most usefully expressed as that folder.
            if len(paths) == 1:
                self.var_source.set(paths[0])
            else:
                parents = {Path(p).parent for p in paths}
                self.var_source.set(str(parents.pop()) if len(parents) == 1 else paths[0])

    def _pick_folder(self) -> None:
        d = filedialog.askdirectory(title="Choose a folder of drawings")
        if d:
            self.var_source.set(d)

    def _job_context(self):
        """Build the JobContext from what is typed in the window."""
        from .models import JobContext
        from .reference.context import default_drawing_number_pattern

        def val(v: tk.StringVar) -> str | None:
            s = v.get().strip()
            return s or None

        job_no = val(self.var_job_number)
        return JobContext(
            job_number=job_no,
            customer=val(self.var_customer),
            project_name=val(self.var_project),
            customer_po=val(self.var_po),
            drawing_number_pattern=default_drawing_number_pattern(job_no) if job_no else None,
        )

    def _pick_job(self) -> None:
        """Optional convenience: fill the fields from an existing job file."""
        f = filedialog.askopenfilename(title="Open a job file",
                                       filetypes=[("Job file", "*.yaml *.yml"),
                                                  ("All files", "*.*")])
        if not f:
            return
        try:
            from .reference.context import load_job_context
            ctx = load_job_context(f)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not read that job file", str(e))
            return
        self.var_job_number.set(ctx.job_number or "")
        self.var_customer.set(ctx.customer or "")
        self.var_project.set(ctx.project_name or "")
        self.var_po.set(ctx.customer_po or "")

    def _save_job(self) -> None:
        """Optional convenience: hand these details to someone else."""
        job_no = self.var_job_number.get().strip()
        f = filedialog.asksaveasfilename(
            title="Save these job details",
            defaultextension=".yaml",
            initialfile=f"job{job_no}.yaml" if job_no else "job.yaml",
            filetypes=[("Job file", "*.yaml")])
        if not f:
            return
        try:
            from .reference.context import save_job_context
            written = save_job_context(self._job_context(), f)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("Could not save the job file", str(e))
            return
        messagebox.showinfo("Job file saved", str(written))

    def _pick_out(self) -> None:
        d = filedialog.askdirectory(title="Where should the marked-up copies go?")
        if d:
            self.var_out.set(d)

    # ---------------------------------------------------------------- updating
    def _check_update(self) -> None:
        """Background: is a newer build published? Silent when not."""
        try:
            info = check_for_update()
        except Exception:  # noqa: BLE001 - never let this surface to the user
            info = None
        if info:
            self._queue.put(("update_available", info))

    def _start_update(self) -> None:
        if self._updating or not self._update_info:
            return
        if self._running:
            messagebox.showinfo(
                "Finish the current run first",
                "AutoCheck is checking drawings right now. Let it finish, then "
                "update.")
            return
        self._updating = True
        self.btn_update.configure(state="disabled")
        self.lbl_update.configure(text="Downloading update…")
        threading.Thread(target=self._update_worker, args=(self._update_info,),
                         daemon=True).start()

    def _update_worker(self, info) -> None:
        try:
            self._queue.put(("update_status", "Downloading update…"))
            new = download_update(info)

            # The gate that matters: never install a build that cannot prove it
            # still works. A build that lost its rules would call every drawing
            # clean, which is the worst failure this tool can have.
            self._queue.put(("update_status", "Checking the update is sound…"))
            ok, detail = verify_update(new)
            if not ok:
                self._queue.put(("update_failed",
                                 f"The update was downloaded but rejected: {detail}.\n\n"
                                 f"Your current version has been left alone."))
                return

            self._queue.put(("update_status", "Installing…"))
            # Record the build we are installing BEFORE handing over to the
            # swap helper, so that if the swap silently fails the next start
            # can say so instead of leaving the user on the old version
            # believing they updated.
            mark_pending_update(info)
            try:
                # The swap renames the running program aside and then moves the
                # new one into its name. Between those two steps there is no
                # AutoCheck.exe, so the window must refuse to close — killing
                # the process in that gap leaves no working copy at all, which
                # is the single worst outcome this feature has.
                self._swapping = True
                try:
                    apply_update(new)
                finally:
                    self._swapping = False
            except Exception as e:  # noqa: BLE001
                # The swap failed. Do NOT strand the user: the download is
                # verified and sound, so park it beside the current program
                # where replacing it is a rename rather than another 130 MB
                # download.
                staged = stage_beside_current(new)
                if staged:
                    # Re-record the pending marker WITH the staged path, so a
                    # restart before the rename points at the file that is
                    # already there instead of asking for it again.
                    mark_pending_update(info, staged=staged)
                    self._queue.put(("update_manual", (staged, str(e))))
                else:
                    self._queue.put(("update_failed", str(e)))
                return
            self._queue.put(("update_done", info))
        except Exception as e:  # noqa: BLE001
            self._queue.put(("update_failed", str(e)))

    # --------------------------------------------------------------- run logic
    def _refresh_run_button(self) -> None:
        ok = bool(self.var_initials.get().strip()) and bool(self.var_source.get().strip())
        self.btn_run.configure(state=("normal" if ok and not self._running else "disabled"))

    def _start_run(self) -> None:
        src = self.var_source.get().strip()
        if not Path(src).exists():
            messagebox.showerror("Cannot find drawings",
                                 f"There is nothing at:\n{src}")
            return
        job_ctx = self._job_context()
        if not job_ctx.job_number:
            if not messagebox.askyesno(
                "No job number entered",
                "Without a job number AutoCheck cannot confirm which job these "
                "drawings belong to, so those checks will be reported as "
                "NEEDS REVIEW instead of passing.\n\n"
                "Continue anyway?"):
                return

        # Remember these for next time.
        save_settings({
            "initials": self.var_initials.get().strip(),
            "out_dir": self.var_out.get().strip(),
            "job_number": self.var_job_number.get().strip(),
            "customer": self.var_customer.get().strip(),
            "project_name": self.var_project.get().strip(),
            "customer_po": self.var_po.get().strip(),
        })

        for i in self.tree.get_children():
            self.tree.delete(i)
        self._set_summary("")
        self._running = True
        self.btn_run.configure(state="disabled")
        self.btn_open.configure(state="disabled")
        self.progress.configure(value=0, maximum=100)
        self.var_status.set("Checking drawings…")
        self.lbl_status.configure(foreground=COL_MUTED)

        t = threading.Thread(target=self._worker,
                             args=(src, self.var_initials.get().strip(), job_ctx,
                                   self.var_out.get().strip(), self.var_flatten.get()),
                             daemon=True)
        t.start()

    def _worker(self, src, initials, job, out, flatten) -> None:
        def progress(done, total, name):
            self._queue.put(("progress", (done, total, name)))
        try:
            result = run_check(src, initials, job, out, flatten=flatten, progress=progress)
            self._queue.put(("done", result))
        except Exception as e:  # noqa: BLE001
            self._queue.put(("error", e))

    def _drain_queue(self) -> None:
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "progress":
                    done, total, name = payload
                    self.progress.configure(maximum=max(total, 1), value=done)
                    if name:
                        self.var_status.set(f"Checking {name}  ({done + 1} of {total})…")
                elif kind == "done":
                    self._finish(payload)
                elif kind == "error":
                    self._running = False
                    self._refresh_run_button()
                    self.var_status.set("The run could not be completed.")
                    self.lbl_status.configure(foreground=COL_FAIL)
                    messagebox.showerror("AutoCheck could not finish", str(payload))
                elif kind == "update_available":
                    self._update_info = payload
                    self.lbl_update.configure(
                        text=f"A newer version is available: {payload.label}")
                    where = location_warning()
                    if where:
                        self.lbl_update_where.configure(text=where)
                        self.lbl_update_where.grid()
                    self.update_bar.grid()
                elif kind == "update_status":
                    self.lbl_update.configure(text=str(payload))
                elif kind == "update_failed":
                    self._updating = False
                    self.btn_update.configure(state="normal")
                    self.lbl_update.configure(text="Update did not install — "
                                                   "still on the current version.")
                    messagebox.showwarning("Update not installed", str(payload))
                elif kind == "update_manual":
                    staged, why = payload
                    self._updating = False
                    self.btn_update.configure(state="normal")
                    self.lbl_update.configure(
                        text="Update downloaded — needs to be put in place by hand.")
                    staged_path = Path(staged)
                    current_name = staged_path.name.replace("-new", "")
                    messagebox.showinfo(
                        "Almost there — one step by hand",
                        f"The new version was downloaded and checked, but "
                        f"AutoCheck could not replace its own program file.\n\n"
                        f"Reason: {why}\n\n"
                        f"The new version is saved here:\n{staged_path}\n\n"
                        f"To finish: close AutoCheck, delete "
                        f"{current_name}, then rename "
                        f"{staged_path.name} to {current_name}.\n\n"
                        f"Your current version keeps working until you do.")
                    _open_folder(staged_path.parent)
                elif kind == "update_done":
                    self.lbl_update.configure(text="Installing update — restarting…")
                    messagebox.showinfo(
                        "Installing the update",
                        f"AutoCheck {payload.label} has been downloaded and "
                        f"checked.\n\n"
                        "This window will now close and the new version should "
                        "open by itself. If it does not, open AutoCheck again "
                        "the way you normally do — it will tell you whether the "
                        "update went in.")
                    self.master.destroy()
                    return
        except queue.Empty:
            pass
        self.after(120, self._drain_queue)

    def on_close(self) -> bool:
        """Handle the window's close button. Returns True if closing is allowed.

        **The swap is the one moment closing is genuinely dangerous.** It renames
        the running program aside and then moves the new one into its name; in
        between there is no AutoCheck.exe. Killing the process there leaves no
        working copy — not even the rollback runs, because there is no exception
        to catch. The gap is short, so refusing to close during it costs the user
        a second and prevents the worst outcome the updater can produce.

        Downloading is different: nothing has been touched yet, so the user may
        abandon it — they are just asked to confirm, since it is a long download
        they may not want to repeat.
        """
        if self._swapping:
            messagebox.showwarning(
                "Please wait — replacing the program file",
                "AutoCheck is replacing its own program file right now.\n\n"
                "This takes only a moment. Closing during it could leave you "
                "with no working copy of AutoCheck, so please wait for it to "
                "finish.")
            return False
        if self._updating and not messagebox.askokcancel(
                "Stop the update?",
                "AutoCheck is still downloading the update.\n\n"
                "Closing now will abandon the download. Your current version "
                "is unaffected."):
            return False
        self.master.destroy()
        return True

    def _finish(self, result: RunResult) -> None:
        self._running = False
        self._result = result
        self._refresh_run_button()
        self.btn_open.configure(state="normal")
        self.progress.configure(value=self.progress["maximum"])

        n_stamp_warnings = 0
        for f in result.files:
            if f.error:
                tag, res = "fail", "ERROR"
            elif f.status is Status.PASS:
                tag, res = "clean", "CLEAN"
            elif f.status is Status.FAIL:
                tag, res = "fail", "ERRORS FOUND"
            else:
                tag, res = "review", "NEEDS REVIEW"
            # A stamp that could not be placed clear of drawing content must be
            # visible in the window, not buried in the summary text: otherwise a
            # green row can ship with a stamp printed over the drawing.
            notes = []
            if f.stamp_warning:
                notes.append("STAMP OVERLAPS DRAWING - check by hand")
                n_stamp_warnings += 1
                if tag == "clean":
                    tag = "review"
            if f.save_note:
                # Not a problem with the drawing - the old copy was open, so this
                # one went to a different file name. Say that, not something else.
                notes.append("SAVED UNDER A NEW NAME - old copy was open")
            note = " | ".join(notes)
            self.tree.insert("", "end", tags=(tag,), values=(
                res, f.source.name,
                f.b_count if not f.error else "-",
                f.review_count if not f.error else "-",
                f.output.name if f.output else (f.error or ""),
                note,
            ))
        self._n_stamp_warnings = n_stamp_warnings

        n = len(result.files)
        parts = [f"{result.n_clean} clean"]
        if result.n_failed:
            parts.append(f"{result.n_failed} with errors")
        if result.n_review:
            parts.append(f"{result.n_review} needing review")
        if result.n_errors:
            parts.append(f"{result.n_errors} could not be processed")
        headline = f"Checked {n} drawing{'s' if n != 1 else ''}: " + ", ".join(parts) + "."

        if n_stamp_warnings:
            headline += (f"  {n_stamp_warnings} stamp(s) could not be placed in "
                         f"clear space — check those by hand.")

        # A batch is only "all clean" when every sheet affirmatively passed.
        if result.n_failed or result.n_review or result.n_errors or n_stamp_warnings:
            if not n_stamp_warnings:
                headline += "  Open the marked-up copies to see what to fix."
            # Real errors and files we could not process at all are both red; a
            # sheet we merely could not verify is amber.
            hard = result.n_failed or result.n_errors
            self.lbl_status.configure(foreground=COL_FAIL if hard else COL_REVIEW)
        else:
            self.lbl_status.configure(foreground=COL_CLEAN)
        self.var_status.set(headline)
        self._set_summary(result.summary)

    def _set_summary(self, text: str) -> None:
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.insert("1.0", text)
        self.txt.configure(state="disabled")

    # ---------------------------------------------------------------- opening
    def _open_results(self) -> None:
        if self._result and self._result.out_dir:
            _open_folder(self._result.out_dir)

    def _open_selected(self, _event) -> None:
        sel = self.tree.selection()
        if not sel or not self._result:
            return
        name = self.tree.item(sel[0], "values")[4]
        if self._result.out_dir:
            target = self._result.out_dir / name
            if target.exists():
                _open_folder(target)


def main() -> None:
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.2)
    except tk.TclError:
        pass
    app = AutoCheckApp(root)
    # Without this, the OS close button destroys the window unconditionally —
    # including in the middle of the swap, when doing so leaves no working
    # AutoCheck.exe at all.
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
    # The update swap happens while the window is still up; the new copy is
    # started only now, so two AutoCheck windows are never open at once.
    finish_update()


if __name__ == "__main__":
    main()
