"""Accio desktop window (Tkinter, ships with Python on Windows)."""
from __future__ import annotations

import os
import shutil
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import __version__
from .engine import Profile, analyze, analyze_many
from .export import export
from .ingest import read_folder, read_table, sheet_names, table_columns

PURPLE = "#4B2E83"
CLASS_COLORS = {"Likely": "#C6EFCE", "Possible": "#FFEB9C", "Unlikely": "#FFFFFF"}


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
def app_dir() -> Path:
    if getattr(sys, "frozen", False):          # PyInstaller exe
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def bundled_profiles() -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_dir()))
    return base / "profiles"


def profiles_dir() -> Path:
    """Profiles live in Documents\\Accio\\profiles so they survive updates."""
    d = Path.home() / "Documents" / "Accio" / "profiles"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = app_dir() / "profiles"
        d.mkdir(parents=True, exist_ok=True)
    src = bundled_profiles()
    if src.exists() and src.resolve() != d.resolve():
        for f in src.glob("*.json"):
            if not (d / f.name).exists():
                shutil.copy(f, d / f.name)
    return d


def open_path(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            os.system(f'open "{path}"')
        else:
            os.system(f'xdg-open "{path}" >/dev/null 2>&1 &')
    except Exception as e:
        messagebox.showerror("Accio", f"Could not open:\n{path}\n\n{e}")


def safe_filename(name: str) -> str:
    return "".join(c for c in name if c not in '<>:"/\\|?*').strip() or "profile"


# --------------------------------------------------------------------------- #
# Highlighted text helper
# --------------------------------------------------------------------------- #
def show_highlighted(text_widget: tk.Text, result):
    text_widget.configure(state="normal")
    text_widget.delete("1.0", "end")
    text_widget.insert("1.0", result.text)
    text_widget.tag_configure("affirmed", background="#FFC7CE", foreground="#9C0006", font=("Segoe UI", 10, "bold"))
    text_widget.tag_configure("uncertain", background="#FFEB9C", foreground="#7F6000", font=("Segoe UI", 10, "bold"))
    text_widget.tag_configure("negated", foreground="#808080", overstrike=True)
    for h in result.hits:
        tag = "negated" if h.negated else ("uncertain" if (h.uncertain or h.historical or h.section == "history") else "affirmed")
        text_widget.tag_add(tag, f"1.0+{h.start}c", f"1.0+{h.end}c")
    text_widget.configure(state="disabled")


def summary_text(result) -> str:
    lines = [f"Classification: {result.classification}    Score: {result.score:g}    "
             f"Requirement met: {'Yes' if result.requirement_met else 'No'}", ""]
    for h in result.hits:
        lines.append(f"• {h.concept}: “{h.term}”  →  {h.status}, {h.section}, {h.contribution:+g} pts")
    if not result.hits:
        lines.append("No keywords found.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Profile editor
# --------------------------------------------------------------------------- #
class ProfileEditor(tk.Toplevel):
    def __init__(self, master, profile: Profile, path: Path | None, on_save):
        super().__init__(master)
        self.title("Accio – Edit search profile")
        self.geometry("900x640")
        self.minsize(760, 520)
        self.transient(master)
        self.on_save, self.path = on_save, path
        self.concepts = [{"name": c.name, "weight": c.weight, "terms": list(c.terms)} for c in profile.concepts]
        self.current = None

        top = ttk.Frame(self, padding=10)
        top.pack(fill="x")
        ttk.Label(top, text="Profile name").grid(row=0, column=0, sticky="w")
        self.name = tk.StringVar(value=profile.name)
        ttk.Entry(top, textvariable=self.name, width=50).grid(row=0, column=1, columnspan=5, sticky="we", padx=5)
        ttk.Label(top, text="Description").grid(row=1, column=0, sticky="w")
        self.desc = tk.StringVar(value=profile.description)
        ttk.Entry(top, textvariable=self.desc, width=90).grid(row=1, column=1, columnspan=5, sticky="we", padx=5, pady=3)

        self.likely = tk.DoubleVar(value=profile.likely_threshold)
        self.possible = tk.DoubleVar(value=profile.possible_threshold)
        self.bonus = tk.DoubleVar(value=profile.impression_bonus)
        for col, (lbl, var, tip) in enumerate([
            ("“Likely” if score ≥", self.likely, ""),
            ("“Possible” if score ≥", self.possible, ""),
            ("Impression bonus ×", self.bonus, ""),
        ]):
            ttk.Label(top, text=lbl).grid(row=2, column=col * 2, sticky="e", pady=4)
            ttk.Spinbox(top, from_=-100, to=1000, increment=0.5, textvariable=var, width=7).grid(
                row=2, column=col * 2 + 1, sticky="w", padx=5)
        top.columnconfigure(5, weight=1)

        body = ttk.Frame(self, padding=(10, 0))
        body.pack(fill="both", expand=True)
        left = ttk.LabelFrame(body, text="Concepts", padding=5)
        left.pack(side="left", fill="y")
        self.lb = tk.Listbox(left, width=32, exportselection=False, font=("Segoe UI", 10))
        self.lb.pack(fill="y", expand=True)
        self.lb.bind("<<ListboxSelect>>", self._select)
        bf = ttk.Frame(left)
        bf.pack(fill="x", pady=4)
        ttk.Button(bf, text="+ Add", command=self._add).pack(side="left", expand=True, fill="x")
        ttk.Button(bf, text="– Remove", command=self._remove).pack(side="left", expand=True, fill="x")

        right = ttk.LabelFrame(body, text="Selected concept", padding=8)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))
        ttk.Label(right, text="Concept name").grid(row=0, column=0, sticky="w")
        self.cname = tk.StringVar()
        ttk.Entry(right, textvariable=self.cname).grid(row=0, column=1, sticky="we", padx=5)
        ttk.Label(right, text="Weight (points)").grid(row=1, column=0, sticky="w", pady=4)
        self.cweight = tk.DoubleVar(value=1)
        ttk.Spinbox(right, from_=-50, to=50, increment=0.5, textvariable=self.cweight, width=7).grid(
            row=1, column=1, sticky="w", padx=5)
        ttk.Label(right, text="Keywords / synonyms — one per line.  * = any ending (microbleed* → microbleeds).\n"
                              "SHORT CAPITALS (e.g. CAA, PRES) match capitals only. Negative weight = argues against.",
                  foreground="#555").grid(row=2, column=0, columnspan=2, sticky="w")
        self.terms = tk.Text(right, height=12, font=("Consolas", 10), undo=True)
        self.terms.grid(row=3, column=0, columnspan=2, sticky="nsew", pady=4)
        right.columnconfigure(1, weight=1)
        right.rowconfigure(3, weight=1)

        req = ttk.LabelFrame(self, text="Required combinations (optional) — one per line, join concepts with  +  . "
                                        "“Likely” needs at least ONE line fully present.", padding=5)
        req.pack(fill="x", padx=10, pady=6)
        self.req = tk.Text(req, height=4, font=("Consolas", 10))
        self.req.pack(fill="x")
        self.req.insert("1.0", "\n".join(" + ".join(g) for g in profile.required_groups))

        bot = ttk.Frame(self, padding=10)
        bot.pack(fill="x")
        ttk.Button(bot, text="Save", command=self._save).pack(side="right")
        ttk.Button(bot, text="Cancel", command=self.destroy).pack(side="right", padx=6)

        self._refresh_list()
        if self.concepts:
            self.lb.selection_set(0)
            self._select()
        self.grab_set()

    def _refresh_list(self):
        self.lb.delete(0, "end")
        for c in self.concepts:
            self.lb.insert("end", f"{c['name']}  ({c['weight']:+g})")

    def _store(self):
        if self.current is None or self.current >= len(self.concepts):
            return
        c = self.concepts[self.current]
        c["name"] = self.cname.get().strip() or "Unnamed"
        try:
            c["weight"] = float(self.cweight.get())
        except (tk.TclError, ValueError):
            pass
        c["terms"] = [t.strip() for t in self.terms.get("1.0", "end").splitlines() if t.strip()]

    def _select(self, *_):
        sel = self.lb.curselection()
        if not sel:
            return
        self._store()
        self.current = sel[0]
        c = self.concepts[self.current]
        self.cname.set(c["name"])
        self.cweight.set(c["weight"])
        self.terms.delete("1.0", "end")
        self.terms.insert("1.0", "\n".join(c["terms"]))
        self._refresh_list()
        self.lb.selection_set(self.current)

    def _add(self):
        self._store()
        self.concepts.append({"name": f"New concept {len(self.concepts) + 1}", "weight": 1, "terms": []})
        self.current = None
        self._refresh_list()
        self.lb.selection_clear(0, "end")
        self.lb.selection_set(len(self.concepts) - 1)
        self._select()

    def _remove(self):
        sel = self.lb.curselection()
        if not sel:
            return
        del self.concepts[sel[0]]
        self.current = None
        self.cname.set("")
        self.terms.delete("1.0", "end")
        self._refresh_list()

    def _save(self):
        self._store()
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("Accio", "Please give the profile a name.", parent=self)
            return
        names = {c["name"] for c in self.concepts}
        groups = []
        for line in self.req.get("1.0", "end").splitlines():
            g = [x.strip() for x in line.split("+") if x.strip()]
            if g:
                bad = [x for x in g if x not in names]
                if bad:
                    messagebox.showwarning("Accio", f"Required combination uses unknown concept(s):\n{', '.join(bad)}",
                                           parent=self)
                    return
                groups.append(g)
        try:
            prof = Profile.from_dict({
                "name": name, "description": self.desc.get(),
                "likely_threshold": float(self.likely.get()), "possible_threshold": float(self.possible.get()),
                "impression_bonus": float(self.bonus.get()), "concepts": self.concepts, "required_groups": groups,
            })
        except Exception as e:
            messagebox.showerror("Accio", f"Profile is not valid:\n{e}", parent=self)
            return
        path = profiles_dir() / (safe_filename(name) + ".json")
        if self.path and self.path != path and self.path.exists():
            self.path.unlink()          # renamed
        prof.save(path)
        self.on_save(path)
        self.destroy()


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class AccioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Accio {__version__} — find diagnoses in report text")
        self.geometry("1100x760")
        self.minsize(900, 620)
        style = ttk.Style(self)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Accent.TButton", font=("Segoe UI", 11, "bold"))
        style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"), foreground=PURPLE)

        self.results = []
        self.last_output = None
        self.profile_paths: dict[str, Path] = {}

        head = ttk.Frame(self, padding=(14, 10))
        head.pack(fill="x")
        ttk.Label(head, text="✦ Accio", style="Title.TLabel").pack(side="left")
        ttk.Label(head, text="   summon the reports you're looking for", foreground="#666",
                  font=("Segoe UI", 11, "italic")).pack(side="left", pady=(10, 0))

        # profile bar (shared by both tabs)
        pbar = ttk.LabelFrame(self, text="Search profile (what are you looking for?)", padding=8)
        pbar.pack(fill="x", padx=12)
        self.profile_var = tk.StringVar()
        self.profile_cb = ttk.Combobox(pbar, textvariable=self.profile_var, state="readonly", width=45)
        self.profile_cb.pack(side="left")
        self.profile_cb.bind("<<ComboboxSelected>>", lambda e: self._profile_changed())
        for txt, cmd in [("Edit", self.edit_profile), ("New", self.new_profile),
                         ("Duplicate", self.dup_profile), ("Delete", self.del_profile),
                         ("Open folder", lambda: open_path(profiles_dir()))]:
            ttk.Button(pbar, text=txt, command=cmd).pack(side="left", padx=3)
        self.profile_desc = ttk.Label(self, text="", foreground="#555", wraplength=1000, padding=(16, 2))
        self.profile_desc.pack(fill="x")

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=12, pady=10)
        self._build_batch(nb)
        self._build_try(nb)

        self.status = tk.StringVar(value="Ready.")
        ttk.Label(self, textvariable=self.status, relief="sunken", anchor="w", padding=4).pack(fill="x", side="bottom")

        self.load_profiles()

    # ------------------------------------------------------------ batch tab
    def _build_batch(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="  Batch search → Excel  ")

        inp = ttk.LabelFrame(f, text="1 · Reports", padding=8)
        inp.pack(fill="x")
        self.mode = tk.StringVar(value="folder")
        ttk.Radiobutton(inp, text="A folder of report files (.txt .docx .pdf .rtf)", variable=self.mode,
                        value="folder", command=self._mode_changed).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Radiobutton(inp, text="One spreadsheet, one report per row (.xlsx .csv)", variable=self.mode,
                        value="table", command=self._mode_changed).grid(row=0, column=2, columnspan=3, sticky="w")
        self.in_path = tk.StringVar()
        ttk.Entry(inp, textvariable=self.in_path).grid(row=1, column=0, columnspan=4, sticky="we", pady=6)
        ttk.Button(inp, text="Browse…", command=self.browse_input).grid(row=1, column=4, padx=5)

        self.tbl = ttk.Frame(inp)
        self.tbl.grid(row=2, column=0, columnspan=5, sticky="w")
        self.sheet_var, self.text_col, self.id_col = tk.StringVar(), tk.StringVar(), tk.StringVar()
        ttk.Label(self.tbl, text="Sheet").pack(side="left")
        self.sheet_cb = ttk.Combobox(self.tbl, textvariable=self.sheet_var, state="readonly", width=18)
        self.sheet_cb.pack(side="left", padx=(3, 12))
        self.sheet_cb.bind("<<ComboboxSelected>>", lambda e: self._load_columns())
        ttk.Label(self.tbl, text="Report text column").pack(side="left")
        self.text_cb = ttk.Combobox(self.tbl, textvariable=self.text_col, state="readonly", width=24)
        self.text_cb.pack(side="left", padx=(3, 12))
        ttk.Label(self.tbl, text="ID column").pack(side="left")
        self.id_cb = ttk.Combobox(self.tbl, textvariable=self.id_col, state="readonly", width=20)
        self.id_cb.pack(side="left", padx=3)
        inp.columnconfigure(3, weight=1)

        out = ttk.LabelFrame(f, text="2 · Excel output", padding=8)
        out.pack(fill="x", pady=8)
        self.out_path = tk.StringVar()
        ttk.Entry(out, textvariable=self.out_path).pack(side="left", fill="x", expand=True)
        ttk.Button(out, text="Save as…", command=self.browse_output).pack(side="left", padx=5)
        self.include_text = tk.BooleanVar(value=True)
        ttk.Checkbutton(out, text="Include highlighted report text", variable=self.include_text).pack(side="left")

        run = ttk.Frame(f)
        run.pack(fill="x")
        self.run_btn = ttk.Button(run, text="✦  Accio!  Run search", style="Accent.TButton", command=self.run_batch)
        self.run_btn.pack(side="left", ipadx=10, ipady=4)
        self.open_btn = ttk.Button(run, text="Open Excel file", command=lambda: open_path(self.last_output),
                                   state="disabled")
        self.open_btn.pack(side="left", padx=8)
        self.progress = ttk.Progressbar(run, mode="determinate")
        self.progress.pack(side="left", fill="x", expand=True, padx=8)
        self.counts = ttk.Label(run, text="", font=("Segoe UI", 10, "bold"))
        self.counts.pack(side="left")

        res = ttk.LabelFrame(f, text="Results — double-click a row to see the report with highlights", padding=5)
        res.pack(fill="both", expand=True, pady=(8, 0))
        filt = ttk.Frame(res)
        filt.pack(fill="x")
        ttk.Label(filt, text="Show:").pack(side="left")
        self.show = {k: tk.BooleanVar(value=True) for k in CLASS_COLORS}
        for k, v in self.show.items():
            ttk.Checkbutton(filt, text=k, variable=v, command=self._fill_tree).pack(side="left", padx=4)
        cols = ("id", "class", "score", "concepts", "source")
        self.tree = ttk.Treeview(res, columns=cols, show="headings", height=10)
        for c, t, w in zip(cols, ("Report ID", "Classification", "Score", "Concepts found", "Source"),
                           (130, 110, 60, 480, 220)):
            self.tree.heading(c, text=t, command=lambda c=c: self._sort(c))
            self.tree.column(c, width=w, anchor="w" if c in ("id", "concepts", "source") else "center")
        for k, col in CLASS_COLORS.items():
            self.tree.tag_configure(k, background=col)
        sb = ttk.Scrollbar(res, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", self._open_report)
        self._mode_changed()

    # ------------------------------------------------------------ try tab
    def _build_try(self, nb):
        f = ttk.Frame(nb, padding=10)
        nb.add(f, text="  Try one report (tune your keywords)  ")
        ttk.Label(f, text="Paste a report below and press Analyze (or Ctrl+Enter). "
                          "Red = counted · Yellow = uncertain/history · Grey strikethrough = negated.",
                  foreground="#555").pack(anchor="w")
        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True, pady=5)
        self.try_in = tk.Text(pw, height=10, font=("Segoe UI", 10), wrap="word", undo=True)
        pw.add(self.try_in, weight=1)
        out = ttk.Frame(pw)
        pw.add(out, weight=2)
        bar = ttk.Frame(out)
        bar.pack(fill="x", pady=4)
        ttk.Button(bar, text="Analyze", style="Accent.TButton", command=self.analyze_one).pack(side="left")
        self.try_class = ttk.Label(bar, text="", font=("Segoe UI", 13, "bold"))
        self.try_class.pack(side="left", padx=15)
        self.try_view = tk.Text(out, height=8, font=("Segoe UI", 10), wrap="word", state="disabled",
                                background="#FAFAFA")
        self.try_view.pack(fill="both", expand=True)
        self.try_expl = tk.Text(out, height=8, font=("Consolas", 9), wrap="word", state="disabled",
                                background="#F4F1FA")
        self.try_expl.pack(fill="x", pady=(5, 0))
        self.try_in.bind("<Control-Return>", lambda e: (self.analyze_one(), "break")[1])

    # ------------------------------------------------------------ profiles
    def load_profiles(self, select: Path | None = None):
        self.profile_paths = {}
        for p in sorted(profiles_dir().glob("*.json")):
            try:
                self.profile_paths[Profile.load(p).name] = p
            except Exception:
                self.profile_paths[f"⚠ {p.name} (invalid)"] = p
        names = list(self.profile_paths)
        self.profile_cb["values"] = names
        if select:
            for n, p in self.profile_paths.items():
                if p == select:
                    self.profile_var.set(n)
        elif names and self.profile_var.get() not in names:
            self.profile_var.set(names[0])
        if not names:
            self.profile_var.set("")
        self._profile_changed()

    def current_profile(self) -> Profile | None:
        p = self.profile_paths.get(self.profile_var.get())
        if not p:
            return None
        try:
            return Profile.load(p)
        except Exception as e:
            messagebox.showerror("Accio", f"Could not read profile {p.name}:\n{e}")
            return None

    def _profile_changed(self):
        prof = self.current_profile() if self.profile_var.get() else None
        self.profile_desc.configure(text=(prof.description[:220] if prof else "Create a profile with “New”."))

    def edit_profile(self):
        prof = self.current_profile()
        if prof:
            ProfileEditor(self, prof, self.profile_paths[self.profile_var.get()], self.load_profiles)

    def new_profile(self):
        prof = Profile.from_dict({
            "name": "My new diagnosis", "description": "Describe what this profile finds.",
            "likely_threshold": 4, "possible_threshold": 2,
            "concepts": [{"name": "Main finding", "weight": 3, "terms": ["keyword one", "keyword two*"]},
                         {"name": "Supporting finding", "weight": 1, "terms": []}],
        })
        ProfileEditor(self, prof, None, self.load_profiles)

    def dup_profile(self):
        prof = self.current_profile()
        if prof:
            prof.name += " (copy)"
            ProfileEditor(self, prof, None, self.load_profiles)

    def del_profile(self):
        p = self.profile_paths.get(self.profile_var.get())
        if p and messagebox.askyesno("Accio", f"Delete profile “{self.profile_var.get()}”?"):
            p.unlink(missing_ok=True)
            self.load_profiles()

    # ------------------------------------------------------------ input/output
    def _mode_changed(self):
        if self.mode.get() == "table":
            self.tbl.grid()
        else:
            self.tbl.grid_remove()

    def browse_input(self):
        if self.mode.get() == "folder":
            p = filedialog.askdirectory(title="Choose the folder with reports")
        else:
            p = filedialog.askopenfilename(title="Choose spreadsheet",
                                           filetypes=[("Spreadsheets", "*.xlsx *.xlsm *.csv"), ("All", "*.*")])
            if p:
                self.in_path.set(p)
                try:
                    sheets = sheet_names(p)
                except Exception as e:
                    messagebox.showerror("Accio", f"Could not open spreadsheet:\n{e}")
                    return
                self.sheet_cb["values"] = sheets
                self.sheet_var.set(sheets[0] if sheets else "")
                self.sheet_cb.configure(state="readonly" if sheets else "disabled")
                self._load_columns()
        if p:
            self.in_path.set(p)
            if not self.out_path.get():
                base = Path(p).parent if Path(p).is_file() else Path(p)
                self.out_path.set(str(base / f"Accio results {datetime.now():%Y-%m-%d %H%M}.xlsx"))

    def _load_columns(self):
        try:
            cols = table_columns(self.in_path.get(), self.sheet_var.get() or None)
        except Exception as e:
            messagebox.showerror("Accio", f"Could not read columns:\n{e}")
            return
        self.text_cb["values"] = cols
        self.id_cb["values"] = ["(row number)"] + cols
        guess_t = next((c for c in cols if any(k in c.lower() for k in ("report", "text", "finding", "impression"))),
                       cols[-1] if cols else "")
        guess_i = next((c for c in cols if any(k in c.lower() for k in ("id", "mrn", "accession", "patient"))),
                       "(row number)")
        self.text_col.set(guess_t)
        self.id_col.set(guess_i)

    def browse_output(self):
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=Path(self.out_path.get() or "Accio results.xlsx").name)
        if p:
            self.out_path.set(p)

    # ------------------------------------------------------------ running
    def run_batch(self):
        prof = self.current_profile()
        src, out = self.in_path.get().strip(), self.out_path.get().strip()
        if not prof:
            return messagebox.showwarning("Accio", "Choose or create a search profile first.")
        if not src or not Path(src).exists():
            return messagebox.showwarning("Accio", "Choose the reports folder or spreadsheet first.")
        if not out:
            return messagebox.showwarning("Accio", "Choose where to save the Excel file.")
        if self.mode.get() == "table" and not self.text_col.get():
            return messagebox.showwarning("Accio", "Choose which column contains the report text.")
        self.run_btn.configure(state="disabled")
        self.open_btn.configure(state="disabled")
        self.status.set("Reading reports…")
        mode, text_col = self.mode.get(), self.text_col.get()
        id_col = None if self.id_col.get() in ("", "(row number)") else self.id_col.get()
        sheet, inc = self.sheet_var.get() or None, self.include_text.get()
        threading.Thread(target=self._worker, args=(prof, mode, src, out, text_col, id_col, sheet, inc),
                         daemon=True).start()

    def _worker(self, prof, mode, src, out, text_col, id_col, sheet, inc):
        try:
            reports = list(read_folder(src) if mode == "folder" else read_table(src, text_col, id_col, sheet))
            if not reports:
                raise ValueError("No reports were found in the selected input.")

            def prog(i, n):
                if i % 25 == 0 or i == n:
                    self.after(0, self._progress, i, n)

            results = analyze_many(reports, prof, prog)
            self.after(0, self.status.set, "Writing Excel file…")
            try:
                export(results, prof, out, include_text=inc)
            except PermissionError:
                raise PermissionError(f"Cannot write {out}.\nIs the file open in Excel? Close it and try again.")
            self.after(0, self._done, results, out)
        except Exception as e:
            traceback.print_exc()
            self.after(0, self._failed, e)

    def _progress(self, i, n):
        self.progress.configure(maximum=n, value=i)
        self.status.set(f"Analyzed {i} of {n} reports…")

    def _done(self, results, out):
        self.results, self.last_output = results, out
        self.run_btn.configure(state="normal")
        self.open_btn.configure(state="normal")
        c = {k: sum(r.classification == k for r in results) for k in CLASS_COLORS}
        self.counts.configure(text=f"Likely {c['Likely']}  ·  Possible {c['Possible']}  ·  Unlikely {c['Unlikely']}")
        self.status.set(f"Done — {len(results)} reports. Saved to {out}")
        self._fill_tree()

    def _failed(self, e):
        self.run_btn.configure(state="normal")
        self.status.set("Failed.")
        messagebox.showerror("Accio", str(e))

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.results):
            if not self.show[r.classification].get():
                continue
            concepts = ", ".join(f"{k} ({v:+g})" for k, v in r.found.items())
            self.tree.insert("", "end", iid=str(i), values=(r.report_id, r.classification, f"{r.score:g}",
                                                             concepts, r.source), tags=(r.classification,))

    def _sort(self, col):
        items = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]
        try:
            items.sort(key=lambda t: float(t[0]), reverse=True)
        except ValueError:
            items.sort()
        for idx, (_, k) in enumerate(items):
            self.tree.move(k, "", idx)

    def _open_report(self, _evt):
        sel = self.tree.selection()
        if not sel:
            return
        r = self.results[int(sel[0])]
        win = tk.Toplevel(self)
        win.title(f"Accio – {r.report_id} – {r.classification}")
        win.geometry("850x650")
        ttk.Label(win, text=f"{r.report_id}   ·   {r.classification}   ·   score {r.score:g}",
                  font=("Segoe UI", 13, "bold"), padding=8).pack(anchor="w")
        t = tk.Text(win, wrap="word", font=("Segoe UI", 10))
        t.pack(fill="both", expand=True, padx=8)
        show_highlighted(t, r)
        e = tk.Text(win, height=10, wrap="word", font=("Consolas", 9), background="#F4F1FA")
        e.pack(fill="x", padx=8, pady=8)
        e.insert("1.0", summary_text(r))
        e.configure(state="disabled")

    def analyze_one(self):
        prof = self.current_profile()
        if not prof:
            return messagebox.showwarning("Accio", "Choose or create a search profile first.")
        r = analyze(self.try_in.get("1.0", "end-1c"), prof, "pasted")
        show_highlighted(self.try_view, r)
        self.try_class.configure(text=f"{r.classification}  (score {r.score:g})",
                                 foreground={"Likely": "#006100", "Possible": "#9C5700"}.get(r.classification, "#444"))
        self.try_expl.configure(state="normal")
        self.try_expl.delete("1.0", "end")
        self.try_expl.insert("1.0", summary_text(r))
        self.try_expl.configure(state="disabled")


def main():
    if sys.platform.startswith("win"):
        try:  # crisp text on high-DPI Windows 11 screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    AccioApp().mainloop()


if __name__ == "__main__":
    main()
