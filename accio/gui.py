"""Accio desktop app — modern interface built with CustomTkinter."""
from __future__ import annotations

import json
import os
import shutil
import sys
import queue
import re
import threading
import traceback
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

import customtkinter as ctk

from . import __version__
from .engine import F_HISTORICAL, F_HISTORY_SECTION, F_PROBABLE, F_UNCERTAIN, Profile, analyze, analyze_many
from .export import (ReviewExportError, ReviewExportIncomplete, ReviewExportLocked, export, export_adjudication, export_review,
                     export_validation, key_path_for, review_privacy_items, review_privacy_preview, reviewer_names,
                     reviewer_paths)
from .pipeline import guard_incomplete, prepare_reports, run_summary
from .transact import key_location_warnings, list_incomplete, recover
from .research import (DESIGNS, collect_label_states, inter_rater, label_column_problem, learn_weights, parse_label,
                       review_sample, sampling_design,
                       sha256_file, validate)
from .project import AUTOSAVE_NAME, load_project, save_project
from .ingest import (col_letter, column_stats, detect_header_row, guess_mapping, mapping_warnings, preview_rows,
                     sheet_names, split_header)

SHORT_VERSION = ".".join(__version__.split(".")[:2])
APP_NAME = f"Accio v{SHORT_VERSION}"
CLASSES = ("Likely", "Possible", "Unlikely")
ROLES = [("MRN", "MRN", True), ("Report text", "Report text", True),
         ("Accession", "Accession number", False), ("Report date", "Report date", False),
         ("Exam", "Exam / study name", False)]
NONE = "— not used —"

# --------------------------------------------------------------------------- #
# Design tokens — Percival design system (light, dark)
# --------------------------------------------------------------------------- #
_L = dict(bg="#f6f7f9", side="#eef0f3", panel="#ffffff", panel2="#f7f8fa", line="#e3e6ea", line2="#d4d8de",
          ink="#15181c", ink2="#2c3138", mut="#68717c", inp="#ffffff", acc="#2563d9", ok="#1f8f4e",
          warn="#a86d00", bad="#cf3a3a")
_D = dict(bg="#0f1115", side="#13161b", panel="#171a20", panel2="#1d2128", line="#262b33", line2="#323843",
          ink="#e8eaed", ink2="#c5cad1", mut="#8b939e", inp="#0c0e12", acc="#4c8dff", ok="#3fb96f",
          warn="#e0a52b", bad="#ef5b5b")


def _mix(c1, c2, p):
    """color-mix(in srgb, c1 p, c2)"""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * p + y * (1 - p)):02x}" for x, y in zip(a, b))


def _t(k):
    return (_L[k], _D[k])


def _tint(k, over="panel", p=0.16):
    return (_mix(_L[k], _L[over], p), _mix(_D[k], _D[over], p))


BG, SIDE, CARD, CARD2, BORDER, LINE2 = _t("bg"), _t("side"), _t("panel"), _t("panel2"), _t("line"), _t("line2")
TEXT, INK2, MUTED, INPUT, ACCENT = _t("ink"), _t("ink2"), _t("mut"), _t("inp"), _t("acc")
FIELD = (_L["panel2"], _D["inp"])          # read-only fields / dropdowns
ACCENT_H = (_mix(_L["acc"], "#ffffff", 0.92), _mix(_D["acc"], "#ffffff", 0.92))
NAV_ACTIVE = _tint("acc", "side")
SELECT = _tint("acc")
CLS_BG = {"Likely": _tint("ok", p=0.12), "Possible": _tint("warn", p=0.12), "Unlikely": CARD}
CLS_PILL = {"Likely": _tint("ok"), "Possible": _tint("warn"), "Unlikely": _tint("mut")}
CLS_FG = {"Likely": _t("ok"), "Possible": _t("warn"), "Unlikely": MUTED}
HL_AFF = (_tint("bad", p=0.18), _t("bad"))
HL_UNC = (_tint("warn", p=0.18), _t("warn"))
HL_NEG = MUTED

FONT = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
MONO = "Consolas" if sys.platform.startswith("win") else "DejaVu Sans Mono"


def col(pair):
    """Resolve a (light, dark) pair for plain tk / ttk widgets."""
    return pair[1] if ctk.get_appearance_mode() == "Dark" else pair[0]


def F(size=13, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


# --------------------------------------------------------------------------- #
# Paths & settings
# --------------------------------------------------------------------------- #
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def session_dir() -> Path:
    """Where the autosaved session (full report text + MRNs) lives. On Windows this is %LOCALAPPDATA%,
    which OneDrive does not sync — Documents often IS synced to the cloud."""
    base = os.environ.get("LOCALAPPDATA")
    d = Path(base) / "Accio" if base else data_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = data_dir()
    return d


def data_dir() -> Path:
    d = Path.home() / "Documents" / "Accio"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = app_dir()
    return d


def asset(*parts) -> Path:
    return Path(getattr(sys, "_MEIPASS", app_dir())) / "assets" / Path(*parts)


_IMG_CACHE: dict = {}


def icon_image(name, state="", hi=False):
    """Line icon as a Tk PhotoImage for the current appearance mode."""
    mode = "dark" if ctk.get_appearance_mode() == "Dark" else "light"
    key = f"{name}_{mode}{'_on' if state == 'on' else ''}{'@2x' if hi else ''}"
    if key not in _IMG_CACHE:
        f = asset("icons", key + ".png")
        _IMG_CACHE[key] = tk.PhotoImage(file=str(f)) if f.exists() else None
    return _IMG_CACHE[key]


def set_window_icon(win):
    """App icon on the title bar and the Windows taskbar (CTk resets it after ~200 ms)."""
    def _apply():
        try:
            if sys.platform.startswith("win") and asset("accio.ico").exists():
                win.iconbitmap(str(asset("accio.ico")))
            else:
                img = tk.PhotoImage(file=str(asset("accio_256.png")))
                win.iconphoto(True, img)
                win._accio_icon = img
        except Exception:
            pass
    _apply()
    win.after(300, _apply)


def profiles_dir() -> Path:
    d = data_dir() / "profiles"
    d.mkdir(parents=True, exist_ok=True)
    src = Path(getattr(sys, "_MEIPASS", app_dir())) / "profiles"
    if src.exists() and src.resolve() != d.resolve():
        for f in src.glob("*.json"):
            if not (d / f.name).exists():
                shutil.copy(f, d / f.name)
    return d


def _file_sha(path):
    try:
        return sha256_file(path)
    except OSError:
        return ""


def load_settings() -> dict:
    try:
        return json.loads((data_dir() / "settings.json").read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(**kw):
    s = load_settings()
    s.update(kw)
    try:
        (data_dir() / "settings.json").write_text(json.dumps(s, indent=2), encoding="utf-8")
    except OSError:
        pass


def open_path(path):
    if not path:
        return
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)  # noqa
        elif sys.platform == "darwin":
            os.system(f'open "{path}"')
        else:
            os.system(f'xdg-open "{path}" >/dev/null 2>&1 &')
    except Exception as e:
        messagebox.showerror(APP_NAME, f"Could not open:\n{path}\n\n{e}")


def safe_filename(name: str) -> str:
    return "".join(c for c in name if c not in '<>:"/\\|?*').strip() or "profile"


def short_path(p: str, n=46) -> str:
    return p if len(p) <= n else "…" + p[-(n - 1):]


# --------------------------------------------------------------------------- #
# Theming for plain tk / ttk widgets
# --------------------------------------------------------------------------- #
class ThemedText(tk.Text):
    registry: list = []

    def __init__(self, master, mono=False, soft=False, size=11, **kw):
        kw.setdefault("font", (MONO, size - 1) if mono else (FONT, size))
        kw.setdefault("padx", 14)
        kw.setdefault("pady", 12)
        super().__init__(master, relief="flat", borderwidth=0, highlightthickness=0, wrap="word", **kw)
        self._soft, self._size = soft, size
        ThemedText.registry.append(self)
        self.retheme()

    def retheme(self):
        try:
            self.configure(background=col(CARD2 if self._soft else CARD), foreground=col(TEXT),
                           insertbackground=col(TEXT), selectbackground=col(SELECT), selectforeground=col(TEXT))
            b = (FONT, self._size, "bold")
            self.tag_configure("affirmed", background=col(HL_AFF[0]), foreground=col(HL_AFF[1]), font=b)
            self.tag_configure("uncertain", background=col(HL_UNC[0]), foreground=col(HL_UNC[1]), font=b)
            self.tag_configure("negated", foreground=col(HL_NEG), overstrike=True)
            self.tag_configure("h1", font=(FONT, self._size + 2, "bold"), foreground=col(ACCENT),
                               spacing1=4, spacing3=6)
            self.tag_configure("muted", foreground=col(MUTED))
        except tk.TclError:
            pass


class ThemedListbox(tk.Listbox):
    registry: list = []

    def __init__(self, master, **kw):
        super().__init__(master, relief="flat", borderwidth=0, highlightthickness=0, activestyle="none",
                         font=(FONT, 11), **kw)
        ThemedListbox.registry.append(self)
        self.retheme()

    def retheme(self):
        try:
            self.configure(background=col(CARD2), foreground=col(TEXT), selectbackground=col(ACCENT),
                           selectforeground="#FFFFFF")
        except tk.TclError:
            pass


TREES: list = []


def _alive(w):
    try:
        return bool(w.winfo_exists())
    except tk.TclError:
        return False


def style_ttk(root):
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Accio.Treeview", background=col(CARD), fieldbackground=col(CARD), foreground=col(TEXT),
                 rowheight=34, borderwidth=0, font=(FONT, 10))
    st.map("Accio.Treeview", background=[("selected", col(SELECT))], foreground=[("selected", col(TEXT))])
    st.configure("Accio.Treeview.Heading", background=col(CARD), foreground=col(MUTED), relief="flat",
                 borderwidth=0, font=(FONT, 9), padding=(8, 9))
    st.map("Accio.Treeview.Heading", background=[("active", col(CARD2))])
    st.layout("Accio.Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    TREES[:] = [t for t in TREES if _alive(t)]
    ThemedText.registry[:] = [w for w in ThemedText.registry if _alive(w)]
    ThemedListbox.registry[:] = [w for w in ThemedListbox.registry if _alive(w)]
    for t in TREES:
        for k in CLASSES:
            t.tag_configure(k, background=col(CLS_BG[k]))
        t.tag_configure("odd", background=col(CARD))
    for w in ThemedText.registry + ThemedListbox.registry:
        w.retheme()


def make_tree(master, columns, widths, height=10):
    frame = ctk.CTkFrame(master, fg_color=CARD, corner_radius=0)
    tree = ttk.Treeview(frame, columns=columns, show="headings", style="Accio.Treeview", height=height)
    ys = ctk.CTkScrollbar(frame, command=tree.yview)
    xs = ctk.CTkScrollbar(frame, command=tree.xview, orientation="horizontal")
    tree.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    for c, w in zip(columns, widths):
        tree.heading(c, text=c)
        tree.column(c, width=w, minwidth=60, anchor="w", stretch=w > 300)
    tree.grid(row=0, column=0, sticky="nsew")
    ys.grid(row=0, column=1, sticky="ns")
    xs.grid(row=1, column=0, sticky="ew")
    frame.grid_rowconfigure(0, weight=1)
    frame.grid_columnconfigure(0, weight=1)
    TREES.append(tree)
    return frame, tree


# --------------------------------------------------------------------------- #
# Small UI building blocks
# --------------------------------------------------------------------------- #
def card(master, **kw):
    return ctk.CTkFrame(master, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER, **kw)


def hline(master, **pack):
    f = ctk.CTkFrame(master, height=1, fg_color=BORDER, corner_radius=0)
    f.pack(fill="x", **pack)
    return f


def step_title(master, num, title, sub=None):
    ctk.CTkLabel(master, text=f"STEP {num}", font=F(11), text_color=MUTED).pack(anchor="w", padx=18, pady=(14, 0))
    ctk.CTkLabel(master, text=title, font=F(15, "bold"), text_color=TEXT).pack(anchor="w", padx=18)
    if sub:
        ctk.CTkLabel(master, text=sub, font=F(12), text_color=MUTED, anchor="w", justify="left").pack(
            fill="x", padx=18)


def ghost_button(master, text, command, width=0, **kw):
    """Percival 'button.b' — panel background, line2 border."""
    return ctk.CTkButton(master, text=text, command=command, width=width or 10, height=32, corner_radius=8,
                         fg_color=CARD, hover_color=CARD2, border_width=1, border_color=LINE2,
                         text_color=TEXT, text_color_disabled=MUTED, font=F(13), **kw)


def accent_button(master, text, command, height=34, **kw):
    """Percival 'button.pri'."""
    return ctk.CTkButton(master, text=text, command=command, height=height, corner_radius=8, fg_color=ACCENT,
                         hover_color=ACCENT_H, text_color="#FFFFFF", font=F(13, "bold"), **kw)


def seg(master, values, command=None, variable=None, height=30):
    """Percival '.seg' — selected option sits on the panel colour."""
    return ctk.CTkSegmentedButton(master, values=values, command=command, variable=variable, font=F(13),
                                  height=height, corner_radius=8, border_width=2, fg_color=CARD2,
                                  selected_color=(_L["panel"], _D["line2"]),
                                  selected_hover_color=(_L["panel"], _D["line2"]), unselected_color=CARD2,
                                  unselected_hover_color=(_L["line"], _D["line"]), text_color=TEXT)


def entry(master, **kw):
    kw.setdefault("height", 34)
    return ctk.CTkEntry(master, corner_radius=8, border_width=1, border_color=LINE2, fg_color=INPUT,
                        text_color=TEXT, placeholder_text_color=MUTED, font=F(13), **kw)


def option_menu(master, values, variable=None, command=None, width=200):
    return ctk.CTkOptionMenu(master, values=values or [""], variable=variable, command=command, width=width,
                             height=34, corner_radius=8, fg_color=FIELD, button_color=FIELD,
                             button_hover_color=CARD2, text_color=TEXT, dropdown_fg_color=CARD,
                             dropdown_text_color=TEXT, dropdown_hover_color=SELECT, font=F(13),
                             dropdown_font=F(13), dynamic_resizing=False)


def pill(master, cls, text):
    return ctk.CTkLabel(master, text=f"  {text}  ", font=F(12, "bold"), corner_radius=11, height=24,
                        fg_color=CLS_PILL[cls], text_color=CLS_FG[cls])


# --------------------------------------------------------------------------- #
# Highlighting helpers
# --------------------------------------------------------------------------- #
def hit_tag(h):
    if h.negated:
        return "negated"
    return "uncertain" if (h.uncertain or h.historical or h.section == "history") else "affirmed"


def show_highlighted(w: tk.Text, result):
    w.configure(state="normal")
    w.delete("1.0", "end")
    w.insert("1.0", result.text)
    for h in result.hits:
        w.tag_add(hit_tag(h), f"1.0+{h.start}c", f"1.0+{h.end}c")
    w.configure(state="disabled")


def show_explanation(w: tk.Text, result):
    w.configure(state="normal")
    w.delete("1.0", "end")
    w.insert("end", f"Evidence  ·  score {result.score:g}  ·  required combination "
                    f"{'met' if result.requirement_met else 'not met'}\n", "h1")
    if not result.hits:
        w.insert("end", "No keywords from this profile were found.", "muted")
    for h in result.hits:
        w.insert("end", f"{h.concept[:28]:<30}")
        w.insert("end", f" {h.term} ", hit_tag(h))
        ch = f" · {h.change}" if h.change else ""
        w.insert("end", f"   {h.status} · {h.section}{ch} · {h.contribution:+g} pts\n", "muted")
    w.configure(state="disabled")


def methods_text(prof: Profile) -> str:
    concepts = "; ".join(f"{c.name} (weight {c.weight:+g}; {len(c.terms)} lexical variants)" for c in prof.concepts)
    req = (" Classification as Likely additionally required the confident presence of at least one of the "
           "following concept combinations: " + "; ".join(" + ".join(g) for g in prof.required_groups) + "."
           ) if prof.required_groups else ""
    return (
        f"Report classification was performed with Accio (version {SHORT_VERSION}), a rule-based natural-language "
        f"processing tool, using the search profile “{prof.name}”. The profile defined {len(prof.concepts)} "
        f"concepts, each represented by a list of synonyms and spelling variants: {concepts}. "
        f"Reports were segmented into sections and sentences, and every concept mention was assessed for "
        f"context: negated mentions (e.g. “no”, “without”, “has resolved”) contributed no points, uncertain "
        f"mentions (e.g. “possible”, “cannot be excluded”) were weighted ×{F_UNCERTAIN:g}, probable mentions "
        f"(e.g. “likely”, “compatible with”) ×{F_PROBABLE:g}, mentions attributed to another person (e.g. family "
        f"history) contributed no points, pseudo-negations (e.g. “no change in”) were not treated as negation, "
        f"mentions referring to "
        f"prior examinations ×{F_HISTORICAL:g}, and mentions within the clinical-history/indication section "
        f"×{F_HISTORY_SECTION:g}; mentions in the impression/conclusion section were weighted "
        f"×{prof.impression_bonus:g}. "
        + ("Single-word terms of seven or more letters were also matched with tolerance for one spelling error "
           "(two for words of eleven or more letters; Damerau–Levenshtein distance); such matches are flagged "
           "as typo-matched. " if prof.fuzzy else "Only exact spellings were matched. ")
        + f"Temporal descriptors (new, increased, decreased, stable, resolved) were recorded for each mention. "
        f"Each concept contributed once per report (its highest-weighted mention). "
        f"Reports scoring ≥ {prof.likely_threshold:g} were classified as Likely, ≥ {prof.possible_threshold:g} "
        f"as Possible, and otherwise as Unlikely.{req}"
    )


def describe_filters(f) -> str:
    if not f:
        return ""
    parts = []
    if f.get("date_from") or f.get("date_to"):
        parts.append(f"dated {f.get('date_from') or '…'} to {f.get('date_to') or '…'}")
    if f.get("exam_contains"):
        parts.append(f"exam contains {f['exam_contains']}")
    return "; ".join(parts)


def modal(win: ctk.CTkToplevel, master):
    set_window_icon(win)
    win.transient(master)
    win.after(150, lambda: (win.lift(), win.focus_force(), win.grab_set()))


# --------------------------------------------------------------------------- #
# Column mapping screen
# --------------------------------------------------------------------------- #
class ColumnMapper(ctk.CTkToplevel):
    """Spreadsheet preview with the real column names. Each column is a card (name, how full it is, what it
    looks like, example values) with a role dropdown and two checkboxes; below is a grid of the first 50 rows
    (click a column name to choose its role, double-click a cell to read it all). The sheet is read on a
    background thread so the window never freezes."""
    PREVIEW_ROWS = 50

    def __init__(self, master, path, sheet, initial, on_done):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Map spreadsheet columns")
        self.geometry("1240x860")
        self.minsize(980, 680)
        self.path, self.on_done, self.initial = path, on_done, dict(initial or {})
        self.raw, self.header, self.data = [], [], []
        self.role, self.also, self.keep, self.cards = {}, set(), set(), {}
        self.tree, self._job, self._first = None, None, True
        self.role_label = {k: lbl for k, lbl, _ in ROLES}
        self.label_role = {lbl: k for k, lbl, _ in ROLES}

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(18, 4))
        ctk.CTkLabel(head, text="Map your columns", font=F(19, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(head, text=f"{Path(path).name}  ·  choose what each column holds. MRN and Report text are "
                                "required; tick extra columns to search them too or to keep them in the export.",
                     font=F(13), text_color=MUTED).pack(anchor="w")
        bar = ctk.CTkFrame(head, fg_color="transparent")
        bar.pack(fill="x", pady=(10, 0))
        sheets = sheet_names(path)
        self.sheet = tk.StringVar(value=sheet or (sheets[0] if sheets else ""))
        if len(sheets) > 1:
            ctk.CTkLabel(bar, text="Sheet", font=F(12), text_color=MUTED).pack(side="left", padx=(0, 8))
            option_menu(bar, sheets, self.sheet, lambda _: self._read(), width=200).pack(side="left", padx=(0, 18))
        ctk.CTkLabel(bar, text="Column names are on row", font=F(12), text_color=MUTED).pack(side="left", padx=(0, 8))
        self.hrow = tk.StringVar(value="1")
        option_menu(bar, ["none"] + [str(i) for i in range(1, 11)], self.hrow, lambda _: self._apply(),
                    width=80).pack(side="left")
        ctk.CTkLabel(bar, text="Dates are", font=F(12), text_color=MUTED).pack(side="left", padx=(18, 8))
        self.date_labels = {"Auto-detect from the column": "auto", "Day first (31/12/2025)": "day-first",
                            "Month first (12/31/2025)": "month-first"}
        inv = {v: k for k, v in self.date_labels.items()}
        self.date_order = tk.StringVar(value=inv.get(self.initial.get("Date order", "auto"),
                                                     "Auto-detect from the column"))
        option_menu(bar, list(self.date_labels), self.date_order, lambda _: self._refresh(),
                    width=230).pack(side="left")
        self.find = entry(bar, width=220, placeholder_text="Find a column…")
        self.find.pack(side="right")
        self.find.bind("<KeyRelease>", lambda _e: self._filter_cols())
        self.loading = ctk.CTkLabel(bar, text="", font=F(12), text_color=MUTED)
        self.loading.pack(side="left", padx=18)

        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", side="bottom", padx=24, pady=(8, 16))
        accent_button(bot, "Use these columns", self._ok, width=200).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=100).pack(side="right", padx=10)
        self.err = ctk.CTkLabel(bot, text="", text_color=("#B91C1C", "#F87171"), font=F(12), justify="left",
                                anchor="w")
        self.err.pack(side="left", fill="x", expand=True)

        flt = card(self)
        flt.pack(fill="x", side="bottom", padx=24, pady=(6, 0))
        fr = ctk.CTkFrame(flt, fg_color="transparent")
        fr.pack(fill="x", padx=18, pady=10)
        ctk.CTkLabel(fr, text="Only include  (optional)", font=F(13, "bold"), text_color=TEXT).pack(side="left")
        f0 = self.initial.get("Filters", {})
        ctk.CTkLabel(fr, text="reports dated from", font=F(12), text_color=MUTED).pack(side="left", padx=(16, 6))
        self.e_from = entry(fr, width=110, placeholder_text="2020-01-01")
        self.e_from.pack(side="left")
        ctk.CTkLabel(fr, text="to", font=F(12), text_color=MUTED).pack(side="left", padx=6)
        self.e_to = entry(fr, width=110, placeholder_text="2025-12-31")
        self.e_to.pack(side="left")
        ctk.CTkLabel(fr, text="exam name contains", font=F(12), text_color=MUTED).pack(side="left", padx=(16, 6))
        self.e_exam = entry(fr, width=220, placeholder_text="MRI brain, MR head")
        self.e_exam.pack(side="left")
        for e, k in ((self.e_from, "date_from"), (self.e_to, "date_to"), (self.e_exam, "exam_contains")):
            if f0.get(k):
                e.insert(0, f0[k])
        self.f_hint = ctk.CTkLabel(flt, text="", font=F(11), text_color=MUTED, anchor="w")
        self.f_hint.pack(fill="x", padx=18, pady=(0, 8))

        self.warn = ctk.CTkLabel(self, text="", font=F(12), text_color=_t("warn"), justify="left", anchor="w")
        self.warn.pack(fill="x", side="bottom", padx=28)

        self.strip = ctk.CTkScrollableFrame(self, orientation="horizontal", height=300, fg_color="transparent")
        self.strip.pack(fill="x", padx=18, pady=(8, 4))

        prev = card(self)
        prev.pack(fill="both", expand=True, padx=24, pady=(4, 0))
        ctk.CTkLabel(prev, text=f"Sheet preview — first {self.PREVIEW_ROWS} rows.  Click a column name to choose "
                                "its role · double-click a cell to read it in full.", font=F(12),
                     text_color=MUTED).pack(anchor="w", padx=18, pady=(10, 4))
        self.prev_holder = ctk.CTkFrame(prev, fg_color="transparent")
        self.prev_holder.pack(fill="both", expand=True, padx=12, pady=(0, 10))

        self._read()
        style_ttk(self)
        modal(self, master)

    # ------------------------------------------------------------ loading (background thread)
    def _read(self):
        self.loading.configure(text="Reading the sheet…")
        box = {}

        sheet = self.sheet.get() or None      # read Tk state here: worker threads must not touch Tk

        def work():
            try:
                box["rows"] = preview_rows(self.path, sheet, n=self.PREVIEW_ROWS + 11)
            except Exception as e:   # noqa: BLE001 - shown to the user
                box["error"] = e
        threading.Thread(target=work, daemon=True).start()
        self._wait(box)

    def _wait(self, box):
        if not self.winfo_exists():
            return
        if not box:
            self.after(80, self._wait, box)
            return
        self.loading.configure(text="")
        if "error" in box:
            messagebox.showerror(APP_NAME, f"Could not read spreadsheet:\n{box['error']}", parent=self)
            return
        self.raw = box["rows"]
        hr = self.initial.get("Header row") if self._first and "Header row" in self.initial else None
        if hr is None:
            hr = detect_header_row(self.raw) if self.raw else 1
        self.hrow.set(str(hr) if hr else "none")
        self._apply()

    def _header_row(self):
        v = self.hrow.get()
        return int(v) if v.isdigit() else 0

    def _apply(self):
        self.header, data = split_header(self.raw, self._header_row())
        self.data = data[:self.PREVIEW_ROWS]
        remembered = load_settings().get("mapping_memory", {}).get(self._signature())
        init = self.initial if self._first else {}
        if remembered:
            guess = remembered
        elif init and all(init.get(k) in self.header for k in ("MRN", "Report text")):
            guess = init
        else:
            guess = guess_mapping(self.header, self.data)
        self._first = False
        self.role = {v: k for k, v in guess.items() if k in self.role_label and v in self.header}
        self.also = {h for h in guess.get("Also search", []) if h in self.header}
        self.keep = {h for h in guess.get("Keep", []) if h in self.header}
        self._build_cards()
        self._build_tree()
        self._refresh()

    def _signature(self):
        return "|".join(self.header)[:3000]

    # ------------------------------------------------------------ column cards
    def _build_cards(self):
        for w in self.strip.winfo_children():
            w.destroy()
        self.cards = {}
        options = [NONE] + [lbl for _k, lbl, _r in ROLES]
        for i, h in enumerate(self.header):
            vals = [r[i] for r in self.data]
            st = column_stats(vals)
            c = ctk.CTkFrame(self.strip, fg_color=CARD, corner_radius=10, border_width=1, border_color=BORDER,
                             width=232, height=286)
            c.pack(side="left", padx=6, pady=4)
            c.pack_propagate(False)
            ctk.CTkLabel(c, text=f"Column {col_letter(i)}", font=F(10), text_color=MUTED).pack(
                anchor="w", padx=12, pady=(8, 0))
            ctk.CTkLabel(c, text=h if len(h) <= 60 else h[:58] + "…", font=F(13, "bold"), text_color=TEXT,
                         wraplength=206, justify="left", anchor="w").pack(fill="x", padx=12)
            ctk.CTkLabel(c, text=f"{st['fill']:.0%} filled · {st['kind']}"
                                 + (f" · ~{st['avg_len']:.0f} chars" if st["kind"] == "long text" else ""),
                         font=F(11), text_color=MUTED, anchor="w").pack(fill="x", padx=12)
            var = tk.StringVar(value=NONE)
            menu = option_menu(c, options, var, lambda v, h=h: self._set_role(h, self.label_role.get(v)),
                               width=206)
            menu.pack(padx=12, pady=(6, 4))
            also_v, keep_v = tk.BooleanVar(), tk.BooleanVar()
            also = ctk.CTkCheckBox(c, text="Also search this text", variable=also_v, font=F(11), text_color=TEXT,
                                   checkbox_width=16, checkbox_height=16, fg_color=ACCENT,
                                   command=lambda h=h, v=also_v: self._toggle(self.also, h, v.get()))
            also.pack(anchor="w", padx=12, pady=1)
            keep = ctk.CTkCheckBox(c, text="Keep in export", variable=keep_v, font=F(11), text_color=TEXT,
                                   checkbox_width=16, checkbox_height=16, fg_color=ACCENT,
                                   command=lambda h=h, v=keep_v: self._toggle(self.keep, h, v.get()))
            keep.pack(anchor="w", padx=12, pady=1)
            sample = [v.replace("\n", " ") for v in vals if v][:5]
            ctk.CTkLabel(c, text="\n".join("• " + (s if len(s) <= 30 else s[:29] + "…") for s in sample)
                         or "(empty in the first rows)", font=F(11), text_color=INK2, justify="left",
                         anchor="nw").pack(fill="both", expand=True, padx=12, pady=(4, 8))
            self.cards[h] = dict(frame=c, var=var, also=also, also_v=also_v, keep=keep, keep_v=keep_v)

    def _filter_cols(self):
        q = self.find.get().strip().lower()
        shown = [h for h in self.header if q in h.lower()] if q else list(self.header)
        for h, cd in self.cards.items():
            cd["frame"].pack_forget()
        for h in shown:
            self.cards[h]["frame"].pack(side="left", padx=6, pady=4)
        if self.tree is not None and shown:
            self.tree.configure(displaycolumns=[self.header.index(h) for h in shown])

    # ------------------------------------------------------------ preview grid
    def _build_tree(self):
        if self.tree is not None:
            self.tree.master.destroy()
        ids = [f"c{i}" for i in range(len(self.header))]
        widths = []
        for i, h in enumerate(self.header):
            longest = max([len(h) + 12] + [min(len(r[i]), 60) for r in self.data[:20]])
            widths.append(max(120, min(380, 8 * longest)))
        frame, self.tree = make_tree(self.prev_holder, ids, widths, height=9)
        frame.pack(fill="both", expand=True)
        for i, h in enumerate(self.header):
            self.tree.heading(ids[i], text=h, command=lambda h=h: self._heading_menu(h))
            self.tree.column(ids[i], stretch=False)
        for row in self.data:
            self.tree.insert("", "end", values=[v.replace("\n", " ")[:300] for v in row])
        self.tree.bind("<Double-1>", self._show_cell)
        style_ttk(self)

    def _heading_menu(self, h):
        m = tk.Menu(self, tearoff=0)
        cur = self.role.get(h)
        for k, lbl, _r in ROLES:
            m.add_command(label=("✓  " if cur == k else "     ") + lbl, command=lambda k=k: self._set_role(h, k))
        m.add_command(label=("✓  " if cur is None else "     ") + "Not used", command=lambda: self._set_role(h, None))
        m.add_separator()
        m.add_command(label=("☑  " if h in self.also else "☐  ") + "Also search this text",
                      command=lambda: self._toggle(self.also, h, h not in self.also))
        m.add_command(label=("☑  " if h in self.keep else "☐  ") + "Keep in export",
                      command=lambda: self._toggle(self.keep, h, h not in self.keep))
        try:
            m.tk_popup(self.winfo_pointerx(), self.winfo_pointery())
        finally:
            m.grab_release()

    def _show_cell(self, ev):
        item, c = self.tree.identify_row(ev.y), self.tree.identify_column(ev.x)
        if not item or not c:
            return
        ci = int(self.tree.cget("displaycolumns")[int(c[1:]) - 1][1:]) \
            if self.tree.cget("displaycolumns") not in ("#all", ("#all",)) else int(c[1:]) - 1
        ri = self.tree.index(item)
        w = ctk.CTkToplevel(self, fg_color=BG)
        w.title(f"{self.header[ci]} — row {ri + 1}")
        w.geometry("720x480")
        t = ThemedText(w, height=20)
        t.pack(fill="both", expand=True, padx=16, pady=16)
        t.insert("1.0", self.data[ri][ci] or "(empty)")
        t.configure(state="disabled")
        modal(w, self)

    # ------------------------------------------------------------ choices
    def _set_role(self, h, key):
        for col_, k in list(self.role.items()):
            if k == key or col_ == h:
                del self.role[col_]
        if key:
            self.role[h] = key
            if key == "Report text":
                self.also.discard(h)
        self._refresh()

    def _toggle(self, bag, h, on):
        (bag.add if on else bag.discard)(h)
        if bag is self.also and self.role.get(h) == "Report text":
            bag.discard(h)
        self._refresh()

    def _mapping(self):
        m = {k: h for h, k in self.role.items()}
        m["Also search"] = [h for h in self.header if h in self.also and self.role.get(h) != "Report text"]
        m["Keep"] = [h for h in self.header if h in self.keep and h not in self.role]
        m["Header row"] = self._header_row()
        m["Date order"] = self.date_labels[self.date_order.get()]
        f = {k: (e.get().strip() if str(e.cget("state")) == "normal" else self.initial.get("Filters", {}).get(k, ""))
             for k, e in (("date_from", self.e_from), ("date_to", self.e_to), ("exam_contains", self.e_exam))}
        m["Filters"] = {k: v for k, v in f.items() if v}
        return m

    def _refresh(self):
        for h, cd in self.cards.items():
            k = self.role.get(h)
            cd["var"].set(self.role_label[k] if k else NONE)
            cd["frame"].configure(border_color=ACCENT if k else (LINE2 if h in self.also or h in self.keep
                                                                  else BORDER), border_width=2 if k else 1)
            cd["also_v"].set(h in self.also)
            cd["keep_v"].set(h in self.keep and k is None)
            cd["also"].configure(state="disabled" if k == "Report text" else "normal")
            cd["keep"].configure(state="disabled" if k else "normal")
        if self.tree is not None:
            for i, h in enumerate(self.header):
                k = self.role.get(h)
                tags = ([self.role_label[k].upper()] if k else []) + (["+ SEARCHED"] if h in self.also else []) \
                    + (["+ KEPT"] if h in self.keep and not k else [])
                txt = f"{h}  ▸ {' '.join(tags)}" if tags else h
                self.tree.heading(f"c{i}", text=txt)
                self.tree.column(f"c{i}", width=max(self.tree.column(f"c{i}", "width"), 7 * len(txt) + 34))
        m = self._mapping()
        missing = [lbl for k, lbl, req in ROLES if req and k not in m]
        self.err.configure(text=("Still to choose: " + ", ".join(missing)) if missing else "")
        warn = mapping_warnings(m, self.header, self.data)
        if "Report date" in m and m["Report date"] in self.header:
            from .dates import AUTO, DMY, MDY, detect_order
            vals = [r[self.header.index(m["Report date"])] for r in self.data]
            found = detect_order(vals)
            if m["Date order"] == AUTO:
                if found == "conflict":
                    warn.append("The date column mixes day-first and month-first dates; ambiguous ones (e.g. "
                                "04/03/2026) will be flagged, not read.")
                elif found is None and any(re.match(r"\s*\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}", v) for v in vals):
                    warn.append("Dates like 04/03/2026 could be day-first or month-first and the first rows do "
                                "not show which. Choose the date format, or they will be flagged as ambiguous.")
            elif found in (DMY, MDY) and found != m["Date order"]:
                warn.append(f"The first rows look {found} but the date format is set to {m['Date order']}; "
                            "dates that contradict it will be flagged as invalid.")
        self.warn.configure(text="\n".join("⚠  " + w for w in warn))
        has_date, has_exam = "Report date" in m, "Exam" in m
        for e, ok in ((self.e_from, has_date), (self.e_to, has_date), (self.e_exam, has_exam)):
            e.configure(state="normal" if ok else "disabled")
        self.f_hint.configure(text="" if has_date and has_exam else
                              "Date filters need a Report date column; the exam filter needs an Exam / study "
                              "name column. Separate several exam words with commas (any one matches).")

    def _ok(self):
        m = self._mapping()
        if "MRN" not in m or "Report text" not in m:
            self.err.configure(text="Please choose the MRN column and the Report text column.")
            return
        from .research import date_key
        for k in ("date_from", "date_to"):
            v = m["Filters"].get(k)
            if v and not re.match(r"\d{4}-\d{2}-\d{2}$", date_key(v)[:10]):
                self.err.configure(text=f"“{v}” is not a date. Use e.g. 2021-03-31 or 31/03/2021.")
                return
        if "Report date" not in m:
            m["Filters"].pop("date_from", None)
            m["Filters"].pop("date_to", None)
        if "Exam" not in m:
            m["Filters"].pop("exam_contains", None)
        mem = load_settings().get("mapping_memory", {})
        mem.pop(self._signature(), None)
        mem[self._signature()] = m
        save_settings(mapping_memory=dict(list(mem.items())[-30:]))   # remember the last 30 layouts
        self.on_done(m, self.sheet.get() or None)
        self.destroy()


POLICY_LABELS = {"Exclude confirmed": "exclude_confirmed",
                 "Exclude confirmed + suspected": "exclude_confirmed_and_suspected", "Include all": "include_all"}
RUN_DEFAULTS = {"dups": "Mark", "policy": "exclude_confirmed", "followup": True, "stable_pct": 10.0, "deid": False, "review_deid": True, "pseudo": False, "also": []}


def run_options() -> dict:
    o = dict(RUN_DEFAULTS)
    o.update(load_settings().get("run_options", {}))
    return o


def describe_run_options(o, current=None) -> str:
    also = [p for p in o.get("also", []) if p != current]
    bits = [{"Remove": "duplicates removed", "Mark": "duplicates marked", "Keep all": "duplicates kept"}[o["dups"]]
            + ("" if o.get("policy", "exclude_confirmed") == "exclude_confirmed" else
               " (suspected excluded)" if o["policy"] == "exclude_confirmed_and_suspected" else " (all counted)"),
            f"follow-up on (stable ±{o['stable_pct']:g}%)" if o["followup"] else "follow-up off"]
    if o["deid"]:
        bits.append("text de-identified")
    if o.get("pseudo"):
        bits.append("MRN pseudonymised")
    if also:
        bits.append(f"+{len(also)} more profile{'s' if len(also) > 1 else ''}")
    return " · ".join(bits)


class RunOptionsDialog(ctk.CTkToplevel):
    """Duplicates, follow-up over time, de-identification and extra profiles for the next run."""

    def __init__(self, master, profile_names, current, on_done):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Run options")
        self.geometry("760x880")
        self.minsize(700, 760)
        self.on_done = on_done
        o = run_options()
        pad = dict(padx=24, pady=(14, 0))
        ctk.CTkLabel(self, text="Run options", font=F(19, "bold"), text_color=TEXT).pack(anchor="w", padx=24,
                                                                                          pady=(18, 0))
        c = card(self)
        c.pack(fill="x", **pad)
        ctk.CTkLabel(c, text="Duplicate reports", font=F(13, "bold"), text_color=TEXT).pack(anchor="w", padx=18,
                                                                                            pady=(12, 0))
        ctk.CTkLabel(c, text="Confirmed duplicates: the same patient (MRN without spaces or leading zeros) with the "
                             "same date and text, an earlier version of the same accession, a same-day report "
                             "contained in another, or an identical file. Mark keeps every report and labels them; "
                             "Remove moves confirmed duplicates to a separate sheet. Reports without an MRN, the "
                             "same text on another date, or in another patient are only flagged, never removed.",
                     font=F(11),
                     text_color=MUTED, wraplength=680, justify="left").pack(anchor="w", padx=18)
        self.dups = tk.StringVar(value=o["dups"])
        seg(c, ["Mark", "Remove", "Keep all"], variable=self.dups).pack(anchor="w", padx=18, pady=(8, 4))
        ctk.CTkLabel(c, text="In patient counts, follow-up, sampling and validation (reports stay in Results):",
                     font=F(11), text_color=MUTED).pack(anchor="w", padx=18)
        inv = {v: k for k, v in POLICY_LABELS.items()}
        self.policy = tk.StringVar(value=inv.get(o.get("policy"), "Exclude confirmed"))
        seg(c, list(POLICY_LABELS), variable=self.policy).pack(anchor="w", padx=18, pady=(4, 14))

        c = card(self)
        c.pack(fill="x", **pad)
        self.fu = ctk.CTkSwitch(c, text="Follow-up over time (patients with several reports)", font=F(13, "bold"),
                                text_color=TEXT, progress_color=ACCENT)
        if o["followup"]:
            self.fu.select()
        self.fu.pack(anchor="w", padx=18, pady=(12, 0))
        ctk.CTkLabel(c, text="Each patient's reports in date order: every measurement gets first → last value, "
                             "change, change per year and Increased / Decreased / Stable / Fluctuating; every "
                             "finding gets New / Resolved / Persistent.", font=F(11), text_color=MUTED,
                     wraplength=680, justify="left").pack(anchor="w", padx=18)
        r = ctk.CTkFrame(c, fg_color="transparent")
        r.pack(anchor="w", padx=18, pady=(8, 14))
        ctk.CTkLabel(r, text="Count as stable if the change is within", font=F(12), text_color=INK2).pack(side="left")
        self.pct = entry(r, width=60)
        self.pct.insert(0, f"{o['stable_pct']:g}")
        self.pct.pack(side="left", padx=6)
        ctk.CTkLabel(r, text="% of the first value", font=F(12), text_color=INK2).pack(side="left")

        c = card(self)
        c.pack(fill="x", **pad)
        self.deid = tk.BooleanVar(value=o["deid"])
        ctk.CTkCheckBox(c, text="De-identify report text in the Excel file", variable=self.deid, font=F(13, "bold"),
                        text_color=TEXT, fg_color=ACCENT, checkbox_width=16, checkbox_height=16).pack(
            anchor="w", padx=18, pady=(12, 0))
        ctk.CTkLabel(c, text="Names after titles or labels, dates, phone numbers, e-mails, postcodes and long ID "
                             "numbers in the text are replaced by [NAME], [DATE] … The MRN column is kept. Rules "
                             "cannot catch everything: check before sharing.", font=F(11), text_color=MUTED,
                     wraplength=680, justify="left").pack(anchor="w", padx=18, pady=(0, 4))
        self.review_deid = tk.BooleanVar(value=o.get("review_deid", True))
        ctk.CTkCheckBox(c, text="Redact report text in reviewer workbooks (recommended)", variable=self.review_deid,
                        font=F(13, "bold"), text_color=TEXT, fg_color=ACCENT, checkbox_width=16,
                        checkbox_height=16).pack(anchor="w", padx=18, pady=(6, 0))
        ctk.CTkLabel(c, text="On by default. Report dates stay (the reviewer needs the chronology). Every passage "
                             "the automated check still flags is shown to you before the workbook is written.",
                     font=F(11), text_color=MUTED, wraplength=680, justify="left").pack(anchor="w", padx=18,
                                                                                         pady=(0, 4))
        self.pseudo = tk.BooleanVar(value=o.get("pseudo", False))
        ctk.CTkCheckBox(c, text="Replace MRN and accession by codes (pseudonymise)", variable=self.pseudo,
                        font=F(13, "bold"), text_color=TEXT, fg_color=ACCENT, checkbox_width=16,
                        checkbox_height=16).pack(anchor="w", padx=18, pady=(6, 0))
        ctk.CTkLabel(c, text="Off by default: the MRN stays in the export. When on, the codes are linked to the "
                             "real numbers in a separate “linkage key” file next to the results; keep it apart.",
                     font=F(11), text_color=MUTED, wraplength=680, justify="left").pack(anchor="w", padx=18,
                                                                                         pady=(0, 14))

        c = card(self)
        c.pack(fill="x", **pad)
        ctk.CTkLabel(c, text="Also run these profiles on the same reports", font=F(13, "bold"),
                     text_color=TEXT).pack(anchor="w", padx=18, pady=(12, 0))
        ctk.CTkLabel(c, text="Their class and score are added to Results, with a “Profiles compared” sheet.",
                     font=F(11), text_color=MUTED).pack(anchor="w", padx=18)
        box = ctk.CTkScrollableFrame(c, fg_color="transparent", height=110)
        box.pack(fill="x", padx=12, pady=(4, 10))
        self.also = {}
        for n in profile_names:
            if n == current or n.startswith("⚠"):
                continue
            v = tk.BooleanVar(value=n in o["also"])
            ctk.CTkCheckBox(box, text=n, variable=v, font=F(12), text_color=TEXT, fg_color=ACCENT,
                            checkbox_width=16, checkbox_height=16).pack(anchor="w", pady=2)
            self.also[n] = v

        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=24, pady=16)
        accent_button(bot, "Save options", self._ok, width=160).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=90).pack(side="right", padx=10)
        self.err = ctk.CTkLabel(bot, text="", text_color=("#B91C1C", "#F87171"), font=F(12))
        self.err.pack(side="left")
        modal(self, master)

    def _ok(self):
        try:
            pct = float(self.pct.get().replace(",", "."))
            assert 0 <= pct <= 100
        except (ValueError, AssertionError):
            self.err.configure(text="Stable margin must be a number from 0 to 100.")
            return
        o = {"dups": self.dups.get(), "policy": POLICY_LABELS[self.policy.get()], "followup": bool(self.fu.get()), "stable_pct": pct,
             "deid": bool(self.deid.get()), "review_deid": bool(self.review_deid.get()),
             "pseudo": bool(self.pseudo.get()), "also": [n for n, v in self.also.items() if v.get()]}
        save_settings(run_options=o)
        self.on_done(o)
        self.destroy()


# --------------------------------------------------------------------------- #
# Labels dialog (validation)
# --------------------------------------------------------------------------- #
class LabelsDialog(ctk.CTkToplevel):
    def __init__(self, master, path, on_done):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Expert labels")
        self.geometry("620x470")
        self.path, self.on_done = path, on_done
        sheets = sheet_names(path)
        self.sheet = tk.StringVar(value=sheets[0] if sheets else "")
        ctk.CTkLabel(self, text="Expert labels", font=F(19, "bold"), text_color=TEXT).pack(anchor="w", padx=24,
                                                                                          pady=(20, 0))
        ctk.CTkLabel(self, text=Path(path).name, font=F(13), text_color=MUTED).pack(anchor="w", padx=24)
        c = card(self)
        c.pack(fill="x", padx=24, pady=14)
        g = ctk.CTkFrame(c, fg_color="transparent")
        g.pack(fill="x", padx=18, pady=16)
        self.key = tk.StringVar(value="MRN")
        self.id_col, self.lab_col = tk.StringVar(), tk.StringVar()
        self.design = tk.StringVar(value="Unknown")
        rows = [("Sheet", None), ("Match reports on", None), ("ID column", self.id_col), ("Label column", self.lab_col),
                ("Cases chosen by", None)]
        for i, (lbl, _v) in enumerate(rows):
            ctk.CTkLabel(g, text=lbl, font=F(13), text_color=MUTED, width=150, anchor="w").grid(row=i, column=0,
                                                                                              sticky="w", pady=5)
        option_menu(g, sheets or [""], self.sheet, lambda _: self._load(), width=300).grid(row=0, column=1)
        seg(g, ["Review ID", "MRN", "Accession"], variable=self.key).grid(row=1, column=1, sticky="w")
        self.id_menu = option_menu(g, [], self.id_col, lambda _: self._count(), width=300)
        self.id_menu.grid(row=2, column=1)
        self.lab_menu = option_menu(g, [], self.lab_col, lambda _: self._count(), width=300)
        self.lab_menu.grid(row=3, column=1)
        option_menu(g, list(DESIGNS), self.design, None, width=300).grid(row=4, column=1)
        self.info = ctk.CTkLabel(self, text="", font=F(12), text_color=MUTED, anchor="w", justify="left")
        self.info.pack(fill="x", padx=24)
        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", side="bottom", padx=24, pady=16)
        accent_button(bot, "Compare with Accio", self._ok, width=180).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=90).pack(side="right", padx=10)
        self._load()
        modal(self, master)

    def _load(self):
        from .ingest import _header_names, _table_rows
        rows = _table_rows(Path(self.path), self.sheet.get() or None)
        self.header = _header_names(rows[0]) if rows else []
        self.rows = rows[1:]
        for m in (self.id_menu, self.lab_menu):
            m.configure(values=self.header or [""])
        low = [h.lower() for h in self.header]
        acc = next((h for h, l in zip(self.header, low) if "accession" in l), None)
        mrn = next((h for h, l in zip(self.header, low) if "mrn" in l or "patient" in l), None)
        lab = next((h for h, l in zip(self.header, low) if l.startswith("patient-level reference label")),
                   next((h for h, l in zip(self.header, low) if not label_column_problem(h) and (
                       "label" in l or "reference" in l or "truth" in l or "diagnosis" in l or "outcome" in l)),
                        self.header[-1] if self.header else ""))
        rid = next((h for h, l in zip(self.header, low) if l == "review id"), None)
        self.key.set("Review ID" if rid else "MRN" if mrn else ("Accession" if acc else "MRN"))
        self.id_col.set(rid or mrn or acc or (self.header[0] if self.header else ""))
        self.design_id, self.mapping_digest, self.row_integrity = "", "", ""
        self.copy_id, self.reviewer = "", ""
        try:                                  # Design ID written by Accio's review sample ("About" sheet)
            from openpyxl import load_workbook
            from .research import COPY_ID, MAPPING_DIGEST, REVIEWER, ROW_INTEGRITY
            wb = load_workbook(self.path, read_only=True)
            try:
                if "About" in wb.sheetnames:
                    for row in wb["About"].iter_rows(values_only=True):
                        if row and row[0] == "Design ID":
                            self.design_id = str(row[1])
                        elif row and row[0] == MAPPING_DIGEST:
                            self.mapping_digest = str(row[1])
                        elif row and row[0] == ROW_INTEGRITY:
                            self.row_integrity = str(row[1])
                        elif row and row[0] == COPY_ID:
                            self.copy_id = str(row[1] or "")
                        elif row and row[0] == REVIEWER:
                            self.reviewer = str(row[1] or "")
            finally:
                wb.close()                    # read-only workbooks keep the file open on Windows
        except Exception:                     # CSV or another workbook: no design id
            pass
        if self.design_id:
            self.design.set(DESIGNS[0])
        self.lab_col.set(lab)
        self._count()

    def _collect(self):
        from .ingest import _fmt
        if self.id_col.get() not in self.header or self.lab_col.get() not in self.header:
            return {}, 0
        self.col_problem = label_column_problem(self.lab_col.get())
        if self.col_problem:
            self.conflicts, self.repeated = 0, 0
            return {}, 0
        ii, li = self.header.index(self.id_col.get()), self.header.index(self.lab_col.get())
        self.strict = bool(self.__dict__.get("mapping_digest"))      # 1.8.8 F6: coded workbooks: 1 / 0 / I only
        self.states = collect_label_states([((_fmt(r[ii]) if ii < len(r) else ""),
                                             (_fmt(r[li]) if li < len(r) and r[li] is not None else None))
                                            for r in self.rows], strict=self.strict)
        labels = self.states["labels"]
        unknown = len(self.states["unrecognised"])
        self.conflicts, self.repeated = len(self.states["conflicting"]), self.states["repeated"]
        self.indeterminate = len(self.states["indeterminate"])
        return labels, unknown

    def confirm_vocabulary(self):
        """Legacy label files (no review codes): words other than 1 / 0 / I are used only after the user confirms
        exactly how each one is read (1.8.8 F6)."""
        from .ingest import _fmt
        from .research import label_vocabulary
        li = self.header.index(self.lab_col.get())
        voc = label_vocabulary(_fmt(r[li]) for r in self.rows if li < len(r) and r[li] is not None)
        if not voc:
            return True
        lines = [f"“{w}” → {m}  ({n}×)" for (w, m), n in sorted(voc.items(), key=lambda x: -x[1])[:25]]
        return messagebox.askyesno(APP_NAME, "This file uses words instead of 1 / 0 / I. Accio would read them as:"
                                   "\n\n" + "\n".join(lines) + ("\n…" if len(voc) > 25 else "")
                                   + "\n\nIs every line correct? Choose No to correct the file (1 = positive, "
                                   "0 = negative, I = indeterminate) and load it again.", parent=self)

    def workbook_info(self):
        """What the label import needs to verify the workbook: its Design ID, mapping digest, row-integrity
        version, (Review ID, row check) of EVERY row of the chosen sheet (labelled or not; 1.8.8) and the
        reviewer's notes by ID (used only after the rows are verified)."""
        from .ingest import _fmt
        from .research import COPY_ID, MAPPING_DIGEST, REVIEWER, ROW_INTEGRITY, norm_id, workbook_rows
        ii = self.header.index(self.id_col.get())
        low = [h.lower() for h in self.header]
        ni = next((i for i, h in enumerate(low) if h == "reviewer notes"), None)
        rows = workbook_rows(self.header, self.rows, self.id_col.get())
        ids = [a for a, _t in rows]
        notes = {norm_id(_fmt(r[ii])): _fmt(r[ni]) for r in self.rows
                 if ni is not None and ii < len(r) and ni < len(r) and r[ii] not in (None, "") and r[ni]}
        return {"Design ID": self.design_id, MAPPING_DIGEST: getattr(self, "mapping_digest", ""), "ids": ids,
                "rows": rows, ROW_INTEGRITY: self.__dict__.get("row_integrity", ""), "notes": notes,
                COPY_ID: self.__dict__.get("copy_id", ""), REVIEWER: self.__dict__.get("reviewer", ""),
                "sha256": _file_sha(self.path)}

    def _count(self):
        labels, unknown = self._collect()
        pos = sum(labels.values())
        self.info.configure(text=f"{len(labels)} labels · {pos} positive · {len(labels) - pos} negative"
                                 + (f" · {unknown} not recognised ("
                                    + ("this workbook accepts only 1, 0 or I" if getattr(self, "strict", False)
                                       else "use 1, 0 or I") + ")" if unknown else "")
                                 + (f" · {self.conflicts} IDs labelled both yes and no (left out)"
                                    if getattr(self, "conflicts", 0) else "")
                                 + (f" · {self.indeterminate} indeterminate (not counted as negative)"
                                    if getattr(self, "indeterminate", 0) else "")
                                 + (f" · {self.repeated} repeated IDs (one label per patient expected)"
                                    if getattr(self, "repeated", 0) else "")
                                 + (f"\nNot usable: {self.col_problem}." if getattr(self, "col_problem", "") else ""))

    def _ok(self):
        labels, unknown = self._collect()
        if not labels:
            self.info.configure(text="No usable labels found — check the columns.", text_color=_t("bad"))
            return
        if not self.__dict__.get("strict") and not self.confirm_vocabulary():
            return
        if self.on_done.__name__ in ("_labels_loaded", "_rater2_loaded"):
            self.on_done(labels, self.key.get(), unknown, self.design.get(), self.design_id,
                         workbook=self.workbook_info(), states=self.states)
        else:
            self.on_done(labels, self.key.get(), unknown)
        self.destroy()


# --------------------------------------------------------------------------- #
# Profile editor
# --------------------------------------------------------------------------- #
class SuggestTermsDialog(ctk.CTkToplevel):
    """Suggest terms from example reports in a spreadsheet: a text column and a positive/negative label column."""

    def __init__(self, master, existing, concept_names, on_add):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Suggest terms from examples")
        self.geometry("900x760")
        self.existing, self.on_add = existing, on_add
        self.header, self.rows, self.checks = [], [], []
        ctk.CTkLabel(self, text="Suggest terms from example reports", font=F(19, "bold"), text_color=TEXT).pack(
            anchor="w", padx=24, pady=(18, 0))
        ctk.CTkLabel(self, text="Choose a spreadsheet with report text and a label column (yes/no, 1/0, positive/"
                                "negative). Words and phrases much more common in positive reports are suggested. "
                                "Plain counting, nothing leaves the computer.", font=F(12), text_color=MUTED,
                     wraplength=840, justify="left").pack(anchor="w", padx=24)
        top = card(self)
        top.pack(fill="x", padx=24, pady=12)
        r = ctk.CTkFrame(top, fg_color="transparent")
        r.pack(fill="x", padx=18, pady=12)
        ghost_button(r, "Choose spreadsheet…", self._pick, width=170).pack(side="left")
        self.text_col, self.lab_col = tk.StringVar(), tk.StringVar()
        ctk.CTkLabel(r, text="Text", font=F(12), text_color=MUTED).pack(side="left", padx=(16, 6))
        self.tm = option_menu(r, [""], self.text_col, width=190)
        self.tm.pack(side="left")
        ctk.CTkLabel(r, text="Label", font=F(12), text_color=MUTED).pack(side="left", padx=(16, 6))
        self.lm = option_menu(r, [""], self.lab_col, width=170)
        self.lm.pack(side="left")
        accent_button(r, "Suggest", self._run, width=100).pack(side="right")
        self.info = ctk.CTkLabel(self, text="", font=F(12), text_color=INK2, anchor="w")
        self.info.pack(fill="x", padx=24)
        self.box = ctk.CTkScrollableFrame(self, fg_color=CARD, corner_radius=10)
        self.box.pack(fill="both", expand=True, padx=24, pady=8)
        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=24, pady=(4, 16))
        ctk.CTkLabel(bot, text="Add ticked terms to", font=F(12), text_color=MUTED).pack(side="left")
        self.target = tk.StringVar(value="New concept")
        option_menu(bot, ["New concept", "New “points against” concept"] + list(concept_names), self.target,
                    width=260).pack(side="left", padx=8)
        accent_button(bot, "Add", self._add, width=90).pack(side="right")
        ghost_button(bot, "Close", self.destroy, width=90).pack(side="right", padx=10)
        modal(self, master)

    def _pick(self):
        p = filedialog.askopenfilename(parent=self, filetypes=[("Spreadsheets", "*.xlsx *.xlsm *.csv")])
        if not p:
            return
        from .ingest import _header_names, _table_rows
        try:
            rows = _table_rows(Path(p))
        except Exception as e:
            return messagebox.showerror(APP_NAME, f"Could not read spreadsheet:\n{e}", parent=self)
        if not rows:
            return
        self.header, self.rows = _header_names(rows[0]), rows[1:]
        for m in (self.tm, self.lm):
            m.configure(values=self.header)
        data = [[str(v or "") for v in r] for r in self.rows[:50]]
        g = guess_mapping(self.header, data)
        self.text_col.set(g.get("Report text", self.header[0]))
        low = [h.lower() for h in self.header]
        self.lab_col.set(next((h for h, l in zip(self.header, low) if any(k in l for k in
                               ("label", "truth", "reference", "outcome", "diagnosis", "positive"))),
                              self.header[-1]))
        self.info.configure(text=f"{Path(p).name}: {len(self.rows):,} rows")

    def _run(self):
        if not self.rows or self.text_col.get() not in self.header or self.lab_col.get() not in self.header:
            return
        from .suggest import suggest_terms
        ti, li = self.header.index(self.text_col.get()), self.header.index(self.lab_col.get())
        pos, neg = [], []
        for r in self.rows:
            t = r[ti] if ti < len(r) else None
            lab = parse_label(r[li]) if li < len(r) and r[li] is not None else None
            if t and lab is not None:
                (pos if lab else neg).append(str(t))
        if len(pos) < 3 or len(neg) < 3:
            self.info.configure(text=f"Need at least 3 positive and 3 negative labelled reports "
                                     f"(found {len(pos)} and {len(neg)}).")
            return
        good, against = suggest_terms(pos, neg, self.existing, min_docs=max(2, len(pos) // 50))
        for w in self.box.winfo_children():
            w.destroy()
        self.checks = []
        self.info.configure(text=f"{len(pos)} positive and {len(neg)} negative reports.  "
                                 "% = share of positive / negative reports containing the term.")
        for title, items, kind in (("More common in POSITIVE reports", good, "for"),
                                   ("More common in NEGATIVE reports (possible points against)", against, "against")):
            ctk.CTkLabel(self.box, text=title, font=F(13, "bold"), text_color=TEXT).pack(anchor="w", padx=8,
                                                                                       pady=(10, 2))
            if not items:
                ctk.CTkLabel(self.box, text="None found.", font=F(12), text_color=MUTED).pack(anchor="w", padx=8)
            for d in items:
                v = tk.BooleanVar()
                ctk.CTkCheckBox(self.box, text=f"{d['term']}    ({d['pos_pct']}% vs {d['neg_pct']}%)", variable=v,
                                font=F(12), text_color=TEXT, fg_color=ACCENT, checkbox_width=16,
                                checkbox_height=16).pack(anchor="w", padx=12, pady=1)
                self.checks.append((v, d["term"], kind))

    def _add(self):
        terms = [t for v, t, _k in self.checks if v.get()]
        if not terms:
            return
        self.on_add(self.target.get(), terms)
        for v, _t, _k in self.checks:
            v.set(False)
        self.info.configure(text=f"Added {len(terms)} term(s) to {self.target.get()}.")


class ProfileEditor(ctk.CTkToplevel):
    def __init__(self, master, profile: Profile, path: Path | None, on_save):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Search profile")
        self.geometry("1040x760")
        self.minsize(880, 620)
        self.on_save, self.path = on_save, path
        self.concepts = [{"name": c.name, "weight": c.weight, "terms": list(c.terms)} for c in profile.concepts]
        self.current = None

        ctk.CTkLabel(self, text="Search profile", font=F(19, "bold"), text_color=TEXT).pack(anchor="w", padx=24,
                                                                                           pady=(20, 0))
        ctk.CTkLabel(self, text="Describe the diagnosis as weighted concepts, each with its synonyms.",
                     font=F(13), text_color=MUTED).pack(anchor="w", padx=24)

        top = card(self)
        top.pack(fill="x", padx=24, pady=12)
        g = ctk.CTkFrame(top, fg_color="transparent")
        g.pack(fill="x", padx=18, pady=14)
        self.name = tk.StringVar(value=profile.name)
        self.desc = tk.StringVar(value=profile.description)
        self.likely = tk.StringVar(value=f"{profile.likely_threshold:g}")
        self.possible = tk.StringVar(value=f"{profile.possible_threshold:g}")
        self.bonus = tk.StringVar(value=f"{profile.impression_bonus:g}")
        for r, (lbl, var) in enumerate([("Name", self.name), ("Description", self.desc)]):
            ctk.CTkLabel(g, text=lbl, font=F(12), text_color=MUTED).grid(row=r, column=0, sticky="w", pady=4)
            entry(g, textvariable=var).grid(row=r, column=1, columnspan=6, sticky="we", padx=10, pady=4)
        for i, (lbl, var) in enumerate([("Likely if score ≥", self.likely), ("Possible if score ≥", self.possible),
                                        ("Impression weight ×", self.bonus)]):
            ctk.CTkLabel(g, text=lbl, font=F(12), text_color=MUTED).grid(row=2, column=i * 2, sticky="w", pady=(8, 0))
            entry(g, textvariable=var, width=70).grid(row=2, column=i * 2 + 1, sticky="w",
                                                                           padx=10, pady=(8, 0))
        self.fuzzy = ctk.CTkSwitch(g, text="Tolerate typos (e.g. “microhemorrages”)", font=F(12),
                                   text_color=TEXT, progress_color=ACCENT)
        if profile.fuzzy:
            self.fuzzy.select()
        self.fuzzy.grid(row=3, column=0, columnspan=6, sticky="w", pady=(10, 0))
        self.sections = ctk.CTkSwitch(g, text="Radiology report sections (history counts less, impression more)",
                                      font=F(12), text_color=TEXT, progress_color=ACCENT)
        if profile.sections:
            self.sections.select()
        self.sections.grid(row=3, column=3, columnspan=4, sticky="w", pady=(10, 0))
        g.grid_columnconfigure(6, weight=1)

        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", side="bottom", padx=24, pady=16)
        accent_button(bot, "Save profile", self._save, width=180).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=100).pack(side="right", padx=10)

        meas = card(self)
        meas.pack(fill="x", side="bottom", padx=24, pady=(8, 0))
        ctk.CTkLabel(meas, text="Measurements  (optional)", font=F(13, "bold"), text_color=TEXT).pack(
            anchor="w", padx=18, pady=(12, 0))
        ctk.CTkLabel(meas, text="Numbers copied into the results, one per line:  Name | words near the number "
                               "| unit (mm, cm, ml, % … or blank for counts / “grade 2”) | max, min or first "
                               "| smallest real change (optional, for follow-up)."
                               + ("  Followed by location: " + ", ".join(m.name for m in profile.measurements
                                                                          if m.locations) + "."
                                  if any(m.locations for m in profile.measurements) else ""),
                     font=F(11), text_color=MUTED).pack(anchor="w", padx=18)
        self.meas = ThemedText(meas, mono=True, soft=True, height=3)
        self.meas.pack(fill="x", padx=18, pady=(6, 14))
        self.meas_adv = {m.name: m.pattern for m in profile.measurements if m.pattern}
        # locations (follow each aneurysm by artery and side) are kept as they are in the profile file
        self.meas_locs = {m.name: (m.locations, m.midline) for m in profile.measurements if m.locations}
        self.meas.insert("1.0", "\n".join(f"{m.name} | {', '.join(m.near)} | {m.unit} | {m.pick}"
                                          + (f" | {m.min_change:g}" if m.min_change else "")
                                          for m in profile.measurements))

        req = card(self)
        req.pack(fill="x", side="bottom", padx=24)
        ctk.CTkLabel(req, text="Required combinations  (optional)", font=F(13, "bold"), text_color=TEXT).pack(
            anchor="w", padx=18, pady=(12, 0))
        ctk.CTkLabel(req, text="One per line, concepts joined with  +  .  “Likely” needs at least one line "
                               "confidently present.", font=F(11), text_color=MUTED).pack(anchor="w", padx=18)
        self.req = ThemedText(req, mono=True, soft=True, height=3)
        self.req.pack(fill="x", padx=18, pady=(6, 14))
        self.req.insert("1.0", "\n".join(" + ".join(g) for g in profile.required_groups))

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=24, pady=(0, 12))
        left = card(body, width=320)
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        ctk.CTkLabel(left, text="Concepts", font=F(13, "bold"), text_color=TEXT).pack(anchor="w", padx=18, pady=(12, 6))
        bf = ctk.CTkFrame(left, fg_color="transparent")
        bf.pack(fill="x", side="bottom", padx=14, pady=12)
        ghost_button(bf, "+  Add concept", self._add).pack(side="left", fill="x", expand=True)
        ghost_button(bf, "Remove", self._remove, width=80).pack(side="left", padx=(6, 0))
        ghost_button(left, "✦  Suggest terms from examples…", self._suggest).pack(fill="x", side="bottom",
                                                                                  padx=14, pady=(0, 0))
        self.lb = ThemedListbox(left, exportselection=False)
        self.lb.pack(fill="both", expand=True, padx=14)
        self.lb.bind("<<ListboxSelect>>", self._select)

        right = card(body)
        right.pack(side="left", fill="both", expand=True, padx=(12, 0))
        rg = ctk.CTkFrame(right, fg_color="transparent")
        rg.pack(fill="both", expand=True, padx=18, pady=12)
        self.cname = tk.StringVar()
        self.cweight = tk.StringVar(value="1")
        ctk.CTkLabel(rg, text="Concept name", font=F(12), text_color=MUTED).grid(row=0, column=0, sticky="w")
        entry(rg, textvariable=self.cname).grid(row=0, column=1, sticky="we", padx=10)
        ctk.CTkLabel(rg, text="Weight (points)", font=F(12), text_color=MUTED).grid(row=1, column=0, sticky="w", pady=8)
        entry(rg, textvariable=self.cweight, width=70).grid(row=1, column=1, sticky="w", padx=10)
        ctk.CTkLabel(rg, text="Keywords / synonyms — one per line.   *  = any ending (microbleed* → microbleeds).\n"
                              "SHORT CAPITALS (CAA, PRES) match capitals only.   Negative weight = evidence against.",
                     font=F(11), text_color=MUTED, justify="left").grid(row=2, column=0, columnspan=2, sticky="w",
                                                                        pady=(0, 6))
        self.terms = ThemedText(rg, mono=True, soft=True, height=10, undo=True)
        self.terms.grid(row=3, column=0, columnspan=2, sticky="nsew")
        rg.grid_columnconfigure(1, weight=1)
        rg.grid_rowconfigure(3, weight=1)

        self._refresh_list()
        if self.concepts:
            self.lb.selection_set(0)
            self._select()
        modal(self, master)

    def _refresh_list(self):
        self.lb.delete(0, "end")
        for c in self.concepts:
            self.lb.insert("end", f"  {c['weight']:+5g}    {c['name']}")

    def _store(self):
        if self.current is None or self.current >= len(self.concepts):
            return
        c = self.concepts[self.current]
        c["name"] = self.cname.get().strip() or "Unnamed"
        try:
            c["weight"] = float(self.cweight.get())
        except ValueError:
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
        self.cweight.set(f"{c['weight']:g}")
        self.terms.delete("1.0", "end")
        self.terms.insert("1.0", "\n".join(c["terms"]))
        self._refresh_list()
        self.lb.selection_set(self.current)

    def _add(self):
        self._store()
        self.concepts.append({"name": f"New concept {len(self.concepts) + 1}", "weight": 1, "terms": []})
        self.current = None
        self._refresh_list()
        self.lb.selection_set(len(self.concepts) - 1)
        self._select()

    def _suggest(self):
        self._store()
        existing = [t for c in self.concepts for t in c["terms"]]
        SuggestTermsDialog(self, existing, [c["name"] for c in self.concepts], self._add_suggested)

    def _add_suggested(self, target, terms):
        self._store()
        names = [c["name"] for c in self.concepts]
        if target in names:
            c = self.concepts[names.index(target)]
        else:
            against = "against" in target
            c = {"name": ("Points against" if against else "Suggested") + f" {len(self.concepts) + 1}",
                 "weight": -2 if against else 1, "terms": []}
            self.concepts.append(c)
        c["terms"] += [t for t in terms if t not in c["terms"]]
        self.current = None
        self._refresh_list()
        i = self.concepts.index(c)
        self.lb.selection_set(i)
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
            return messagebox.showwarning(APP_NAME, "Please give the profile a name.", parent=self)
        names = {c["name"] for c in self.concepts}
        groups = []
        for line in self.req.get("1.0", "end").splitlines():
            g = [x.strip() for x in line.split("+") if x.strip()]
            if g:
                bad = [x for x in g if x not in names]
                if bad:
                    return messagebox.showwarning(APP_NAME, "Required combination uses unknown concept(s):\n"
                                                  + ", ".join(bad), parent=self)
                groups.append(g)
        measurements = []
        for line in self.meas.get("1.0", "end").splitlines():
            parts = [x.strip() for x in line.split("|")]
            if not parts[0]:
                continue
            parts += [""] * (5 - len(parts))
            if parts[3] not in ("", "max", "min", "first"):
                return messagebox.showwarning(APP_NAME, f"Measurement “{parts[0]}”: the last part must be max, "
                                                        "min or first.", parent=self)
            d = {"name": parts[0], "near": [w.strip() for w in parts[1].split(",") if w.strip()],
                 "unit": parts[2], "pick": parts[3] or "max"}
            if parts[4]:
                try:
                    d["min_change"] = float(parts[4].replace(",", "."))
                except ValueError:
                    return messagebox.showwarning(APP_NAME, f"Measurement “{parts[0]}”: the smallest change must "
                                                            "be a number, e.g. 1", parent=self)
            if parts[0] in self.meas_locs:
                d["locations"], d["midline"] = self.meas_locs[parts[0]]
            if parts[0] in self.meas_adv:
                d["pattern"] = self.meas_adv[parts[0]]
            if not d["near"] and not d.get("pattern"):
                return messagebox.showwarning(APP_NAME, f"Measurement “{parts[0]}” needs at least one word to look "
                                                        "for, e.g.  Aneurysm size | aneurysm* | mm", parent=self)
            measurements.append(d)
        try:
            prof = Profile.from_dict({
                "name": name, "description": self.desc.get(),
                "likely_threshold": float(self.likely.get()), "possible_threshold": float(self.possible.get()),
                "impression_bonus": float(self.bonus.get()), "concepts": self.concepts, "required_groups": groups,
                "fuzzy": bool(self.fuzzy.get()), "measurements": measurements,
                "sections": bool(self.sections.get()),
            })
        except Exception as e:
            return messagebox.showerror(APP_NAME, f"Profile is not valid:\n{e}", parent=self)
        path = profiles_dir() / (safe_filename(name) + ".json")
        if self.path and self.path != path and self.path.exists():
            self.path.unlink()
        prof.save(path)
        self.on_save(path)
        self.destroy()


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class PrivacyReviewDialog(ctk.CTkToplevel):
    """1.8.8 F7 (Q6): every passage the automated check flags in the text a reviewer would see is shown here
    BEFORE the reviewer workbook is written. Each must be redacted, edited, or kept with a reason. Cancel writes
    nothing. The decisions are recorded in the key file ('Privacy review')."""
    ACTIONS = ("Redact", "Edit", "Keep")

    def __init__(self, master, items):
        super().__init__(master)
        self.title("Privacy review — every flagged passage")
        self.geometry("980x640")
        self.items, self.result, self.rows = items, None, []
        ctk.CTkLabel(self, text=f"{len(items)} passage(s) flagged in the text the reviewer would see. Decide for "
                     "each: Redact (replaced by [REDACTED]), Edit (type the replacement) or Keep (give the reason). "
                     "Automated checks miss things: read the reports too. This is not certified de-identification.",
                     font=F(12), wraplength=930, justify="left").pack(anchor="w", padx=18, pady=(14, 6))
        box = ctk.CTkScrollableFrame(self, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=12)
        for it in items:
            fr = ctk.CTkFrame(box, fg_color=CARD2)
            fr.pack(fill="x", pady=3)
            ctk.CTkLabel(fr, text=f"{it['category']}:  “{it['passage']}”", font=F(12, "bold"), anchor="w").pack(
                anchor="w", padx=10, pady=(6, 0))
            ctk.CTkLabel(fr, text=it["context"], font=F(11), text_color=MUTED, wraplength=900, justify="left",
                         anchor="w").pack(anchor="w", padx=10)
            line = ctk.CTkFrame(fr, fg_color="transparent")
            line.pack(fill="x", padx=10, pady=(2, 8))
            var = tk.StringVar(value="")
            ctk.CTkSegmentedButton(line, values=list(self.ACTIONS), variable=var, font=F(11)).pack(side="left")
            ent = ctk.CTkEntry(line, placeholder_text="replacement text (Edit) or reason (Keep)", width=520)
            ent.pack(side="left", padx=10)
            self.rows.append((it, var, ent))
        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=18, pady=12)
        ctk.CTkLabel(bot, text="Reviewed by:", font=F(12)).pack(side="left")
        self.who = ctk.CTkEntry(bot, width=160)
        self.who.pack(side="left", padx=6)
        ghost_button(bot, "Redact all undecided", self.redact_rest, width=170).pack(side="left", padx=8)
        accent_button(bot, "Create workbook", self._ok, width=160).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=90).pack(side="right", padx=8)
        self.err = ctk.CTkLabel(self, text="", text_color=("#B91C1C", "#F87171"), font=F(12))
        self.err.pack(anchor="w", padx=18, pady=(0, 8))
        self.transient(master)
        self.grab_set()

    def redact_rest(self):
        for _it, var, _e in self.rows:
            if not var.get():
                var.set("Redact")

    def decisions(self):
        """{"decisions": {...}, "acknowledged_by": ...} or raises ValueError naming what is missing."""
        out, missing = {}, []
        for it, var, ent in self.rows:
            a, txt = var.get(), ent.get().strip()
            if a == "Redact":
                out[it["key"]] = {"action": "redact"}
            elif a == "Edit" and txt:
                out[it["key"]] = {"action": "edit", "text": txt}
            elif a == "Keep" and txt:
                out[it["key"]] = {"action": "keep", "reason": txt}
            else:
                missing.append(it["passage"])
        if missing:
            raise ValueError(f"{len(missing)} passage(s) still need a decision (Edit needs the replacement, Keep "
                             f"needs a reason), e.g. “{missing[0]}”.")
        if not self.who.get().strip():
            raise ValueError("Enter who reviewed the passages (name or initials).")
        return {"decisions": out, "acknowledged_by": self.who.get().strip()}

    def _ok(self):
        try:
            self.result = self.decisions()
        except ValueError as e:
            self.err.configure(text=str(e))
            return
        self.destroy()


class ReferenceDialog(ctk.CTkToplevel):
    """Choose the reference standard for validation (1.8.8 F3). The choice is written into the report."""

    def __init__(self, master, choices, current, on_done):
        super().__init__(master)
        self.title("Reference standard")
        self.on_done = on_done
        self.var = tk.StringVar(value=current or "")
        ctk.CTkLabel(self, text="Validate Accio against which labels?", font=F(14, "bold")).pack(
            anchor="w", padx=18, pady=(16, 8))
        for c in choices:
            ctk.CTkRadioButton(self, text=c, variable=self.var, value=c, font=F(12)).pack(anchor="w", padx=24, pady=3)
        ctk.CTkLabel(self, text="Units without a final label are left out (never counted as negative). The report "
                     "names the reference used.", font=F(11), wraplength=460, justify="left").pack(
            anchor="w", padx=18, pady=(10, 6))
        accent_button(self, "Use this reference", self._ok, width=180).pack(anchor="e", padx=18, pady=(4, 16))
        self.transient(master)
        self.grab_set()

    def _ok(self):
        if not self.var.get():
            return messagebox.showwarning(APP_NAME, "Choose one of the options.", parent=self)
        if self.on_done(self.var.get()):
            self.destroy()


class AccioApp(ctk.CTk):
    # 1.9: the application is organised around the research workflow, in the order a study uses it
    PAGES = (("Projects", "methods", "Projects",
              "A project keeps the results, the run details and the settings of one study together."),
             ("Import & Process", "analyze", "Import & Process",
              "Choose a search profile, choose your reports, run. Shows what was read, what failed, what to check."),
             ("Explore Cohort", "report", "Explore Cohort",
              "Every report with its classification. Search, filter and read the evidence."),
             ("Research & Validation", "validate", "Research & Validation",
              "Blinded review sample, expert labels, agreement and accuracy against a reference standard."),
             ("Export & Reports", "methods", "Export & Reports",
              "The Excel results, the validation report and a methods paragraph for your paper."),
             ("Test a profile", "report", "Test a profile",
              "Paste one report to see how the active profile reads it, before running a whole study."))
    PAGE_BUILDERS = {"Projects": "_page_projects", "Import & Process": "_page_import",
                     "Explore Cohort": "_page_explore", "Research & Validation": "_page_validate",
                     "Export & Reports": "_page_export", "Test a profile": "_page_single"}
    HOME = "Import & Process"

    def __init__(self):
        self.settings = load_settings()
        ctk.set_appearance_mode(self.settings.get("theme", "dark"))
        super().__init__(fg_color=BG)
        _IMG_CACHE.clear()            # icons belong to one Tk interpreter; a new window needs its own
        set_window_icon(self)
        self.hi = self._get_window_scaling() >= 1.5
        self.title("Accio")
        self.geometry("1360x860")
        self.minsize(1120, 720)

        self.results = []
        self.last_output = None
        self.profile_paths: dict[str, Path] = {}
        self.mapping: dict = self.settings.get("mapping", {})
        self.sheet = None
        self.cls_filter = "All"
        self.val = None
        self._q = queue.Queue()

        self.grid_columnconfigure(2, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        ctk.CTkFrame(self, width=1, height=20, fg_color=BORDER, corner_radius=0).grid(row=0, column=1, sticky="ns")
        self.pages = {}
        for name, _icon, title, sub in self.PAGES:
            outer = ctk.CTkFrame(self, fg_color=BG, corner_radius=0)
            outer.grid(row=0, column=2, sticky="nsew")
            hdr = ctk.CTkFrame(outer, fg_color="transparent", height=64)
            hdr.pack(fill="x", padx=28, pady=(18, 14))
            left = ctk.CTkFrame(hdr, fg_color="transparent")
            left.pack(side="left")
            ctk.CTkLabel(left, text=title, font=F(19, "bold"), text_color=TEXT, height=24).pack(anchor="w")
            ctk.CTkLabel(left, text=sub, font=F(13), text_color=MUTED, height=18).pack(anchor="w")
            right = ctk.CTkFrame(hdr, fg_color="transparent")
            right.pack(side="right")
            hline(outer)
            wrap = ctk.CTkFrame(outer, fg_color="transparent")
            wrap.pack(fill="both", expand=True, padx=28, pady=(22, 22))
            getattr(self, self.PAGE_BUILDERS[name])(wrap, right)
            if not right.winfo_children():       # an empty frame defaults to 200 px and pushed the title down
                right.configure(width=1, height=1)
            self.pages[name] = outer
        style_ttk(self)
        self.show_page(self.HOME)
        self._update_project_info()
        self.load_profiles(Path(self.settings["profile"]) if self.settings.get("profile") else None)
        self._update_source_label()
        self.after(100, self._poll)
        self._bind_shortcuts()
        old = data_dir() / AUTOSAVE_NAME          # v1.3 kept it in Documents (possibly cloud-synced)
        last = session_dir() / AUTOSAVE_NAME
        if old.exists() and old != last:
            try:
                shutil.move(str(old), str(last))
            except OSError:
                pass
        if last.exists() and self.settings.get("autosave", True):
            self.after(400, lambda: self.open_project(str(last), quiet=True))
        self.after(700, self.check_interrupted_exports)

    def check_interrupted_exports(self):
        """1.8.8 (F5): exports that did not finish (crash, power loss, failed rollback) are shown at start-up with
        what is on disk. Nothing is deleted or restored unless the user chooses it."""
        from .export import verify_published_pair
        try:
            items = list_incomplete()
        except OSError:
            return
        for it in items:
            lines = [f"Transaction: {it['txid']}  (started {it['started']}, last step: {it['state']})",
                     f"Recovery folder: {it['recovery_dir']}", ""]
            for role, f in it["files"].items():
                lines.append(f"• {role}: {f['destination']}\n    on disk: {f['on_disk']}"
                             + ("; previous version kept" if f["previous_version_kept"] else "")
                             + ("; temporary .part file present" if f["part_file"] else ""))
            lines += ["", it["sensitive"], "",
                      "Yes = restore the previous state (remove only files this export wrote, put back the files "
                      "it replaced).",
                      ("No = keep the new files (they are all in place; they will be checked as a pair first)."
                       if it["all_new_published"] else "No = not available: the new files are not all in place."),
                      "Cancel = decide later (you will be asked again next time)."]
            ans = messagebox.askyesnocancel(APP_NAME + " — export did not finish", "\n".join(lines))
            if ans is None or (ans is False and not it["all_new_published"]):
                continue
            res = recover(it["txid"], "restore" if ans else "keep", verify=verify_published_pair)
            if res["ok"]:
                messagebox.showinfo(APP_NAME, ("Previous state restored." if ans else "New files kept.")
                                    + (f"\nReplaced files were kept in “{res['previous_dir']}”."
                                       if res.get("previous_dir") else ""))
            else:
                messagebox.showerror(APP_NAME, "Recovery could not finish:\n\n• " + "\n• ".join(res["problems"])
                                     + f"\n\nNothing else was changed. The recovery folder is “{it['recovery_dir']}”.")

    def _poll(self):
        """Run UI updates posted by the worker thread (Tk is not thread-safe)."""
        try:
            while True:
                fn, args = self._q.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        self.after(80, self._poll)

    def _ui(self, fn, *args):
        self._q.put((fn, args))

    # ------------------------------------------------------------ sidebar (Percival #side)
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=250, corner_radius=0, fg_color=SIDE)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.pack_propagate(False)
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.pack(fill="x", padx=18, pady=(18, 16))
        try:
            self._logo = tk.PhotoImage(file=str(asset("accio_64.png" if self.hi else "accio_32.png")))
            ctk.CTkLabel(brand, text="", image=self._logo, width=32, height=32).pack(side="left")
        except Exception:
            ctk.CTkLabel(brand, text="✦", width=30, height=30, corner_radius=8, fg_color=ACCENT,
                         text_color="#FFFFFF", font=F(15, "bold")).pack(side="left")
        ctk.CTkLabel(brand, text="Accio", font=F(17, "bold"), text_color=TEXT).pack(side="left", padx=10)
        ctk.CTkLabel(brand, text=f"v{SHORT_VERSION}", font=F(11), text_color=MUTED).pack(side="left", pady=(3, 0))

        ctk.CTkLabel(sb, text="WORKSPACE", font=F(11), text_color=MUTED, anchor="w").pack(fill="x", padx=20,
                                                                                         pady=(4, 4))
        self.nav = {}
        for name, icon, _t1, _t2 in self.PAGES:
            if name == "Test a profile":
                ctk.CTkLabel(sb, text="TOOLS", font=F(11), text_color=MUTED, anchor="w").pack(fill="x", padx=20,
                                                                                         pady=(14, 4))
            b = ctk.CTkButton(sb, text=f"  {name}", anchor="w", height=36, corner_radius=8, compound="left",
                              fg_color="transparent", hover_color=CARD2, text_color=INK2, font=F(14),
                              command=lambda n=name: self.show_page(n))
            b.pack(fill="x", padx=10, pady=1)
            self.nav[name] = b

        foot = ctk.CTkFrame(sb, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=10, pady=(0, 14))
        hline(foot, pady=(0, 12))
        ctk.CTkLabel(foot, text="APPEARANCE", font=F(11), text_color=MUTED, anchor="w").pack(fill="x", padx=8)
        self.theme_seg = seg(foot, ["☀  Light", "☾  Dark"], command=self.set_theme)
        self.theme_seg.set("☾  Dark" if ctk.get_appearance_mode() == "Dark" else "☀  Light")
        self.theme_seg.pack(fill="x", padx=8, pady=(6, 12))
        ctk.CTkLabel(foot, text="Local · offline", font=F(12, "bold"), text_color=INK2, anchor="w").pack(fill="x", padx=8)
        ctk.CTkLabel(foot, text="Nothing leaves this PC.", font=F(12), text_color=MUTED,
                     anchor="w").pack(fill="x", padx=8)
        self.autosave_sw = ctk.CTkSwitch(foot, text="Remember last session", font=F(12), text_color=INK2,
                                         progress_color=ACCENT, command=self._autosave_toggled)
        if self.settings.get("autosave", True):
            self.autosave_sw.select()
        self.autosave_sw.pack(fill="x", padx=8, pady=(8, 0))
        hline(foot, pady=(12, 8))
        ctk.CTkLabel(foot, text="Developed by", font=ctk.CTkFont(family=FONT, size=10, slant="italic"),
                     text_color=MUTED, anchor="w", height=14).pack(fill="x", padx=8)
        ctk.CTkLabel(foot, text="Selim Tarabeah, MBBCh", font=ctk.CTkFont(family=FONT, size=11, slant="italic"),
                     text_color=INK2, anchor="w", height=16).pack(fill="x", padx=8)

    def show_page(self, name):
        self.current_page = name
        self.pages[name].tkraise()
        icons = {n: ic for n, ic, _a, _b in self.PAGES}
        for n, b in self.nav.items():
            on = n == name
            img = icon_image(icons[n], "on" if on else "", self.hi)
            if img is not None:
                b.configure(image=img)
            b.configure(fg_color=NAV_ACTIVE if on else "transparent", text_color=TEXT if on else INK2,
                        hover_color=NAV_ACTIVE if on else CARD2, font=F(14, "bold" if on else "normal"))

    def set_theme(self, value):
        mode = "dark" if "Dark" in value else "light"
        self.theme_seg.set("☾  Dark" if mode == "dark" else "☀  Light")
        ctk.set_appearance_mode(mode)
        save_settings(theme=mode)
        self.after(50, lambda: (style_ttk(self), self.show_page(getattr(self, "current_page", self.HOME))))

    # ------------------------------------------------------------ analyze page
    def _page_import(self, page, hdr):
        ghost_button(hdr, "Explore cohort →", lambda: self.show_page("Explore Cohort"), width=150).pack(side="right")

        steps = ctk.CTkFrame(page, fg_color="transparent")
        steps.pack(fill="x")
        for i in range(3):
            steps.grid_columnconfigure(i, weight=1, uniform="s")

        # 1 profile
        c1 = card(steps)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        step_title(c1, 1, "Search profile")
        self.profile_var = tk.StringVar()
        self.profile_menu = option_menu(c1, [], self.profile_var, lambda _: self._profile_changed(), width=300)
        self.profile_menu.pack(fill="x", padx=18, pady=(10, 6))
        self.profile_desc = ctk.CTkLabel(c1, text="", font=F(12), text_color=MUTED, justify="left", anchor="w",
                                         wraplength=320)
        self.profile_desc.pack(fill="x", padx=18)
        bf = ctk.CTkFrame(c1, fg_color="transparent")
        bf.pack(fill="x", padx=18, pady=(10, 16), side="bottom")
        for i, (t, cmd) in enumerate((("Edit", self.edit_profile), ("New", self.new_profile),
                                      ("Copy", self.dup_profile), ("Delete", self.del_profile))):
            b = ghost_button(bf, t, cmd)
            if t == "Delete":
                b.configure(text_color=_t("bad"))
            b.grid(row=0, column=i, sticky="we", padx=2)
            bf.grid_columnconfigure(i, weight=1)

        # 2 reports
        c2 = card(steps)
        c2.grid(row=0, column=1, sticky="nsew", padx=7)
        step_title(c2, 2, "Reports")
        self.mode = tk.StringVar(value=self.settings.get("mode_v2", "Excel / CSV"))
        seg(c2, ["Excel / CSV", "Folder of files"], command=lambda _: self._mode_changed(),
            variable=self.mode).pack(fill="x", padx=18, pady=(10, 8))
        self.in_path = tk.StringVar(value=self.settings.get("last_input", ""))
        row = ctk.CTkFrame(c2, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.in_label = ctk.CTkLabel(row, text="", font=F(13), text_color=TEXT, anchor="w", fg_color=FIELD,
                                     corner_radius=8, height=34)
        self.in_label.pack(side="left", fill="x", expand=True)
        ghost_button(row, "Browse", self.browse_input, width=80).pack(side="left", padx=(6, 0))
        self.map_label = ctk.CTkLabel(c2, text="", font=ctk.CTkFont(family=MONO, size=11), text_color=MUTED,
                                      justify="left", anchor="w")
        self.map_label.pack(fill="x", padx=18, pady=(8, 0))
        self.map_btn = ghost_button(c2, "⇄  Map columns…", self.open_mapper)
        self.map_btn.pack(fill="x", padx=18, pady=(8, 16), side="bottom")

        # 3 run
        c3 = card(steps)
        c3.grid(row=0, column=2, sticky="nsew", padx=(7, 0))
        step_title(c3, 3, "Run")
        self.out_path = tk.StringVar()
        row = ctk.CTkFrame(c3, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(10, 0))
        self.out_label = ctk.CTkLabel(row, text="  Choose where to save", font=F(13), text_color=MUTED,
                                      anchor="w", fg_color=FIELD, corner_radius=8, height=34)
        self.out_label.pack(side="left", fill="x", expand=True)
        ghost_button(row, "Save as", self.browse_output, width=80).pack(side="left", padx=(6, 0))
        self.include_text = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(c3, text="Include highlighted report text", variable=self.include_text, font=F(13),
                        text_color=TEXT, fg_color=ACCENT, hover_color=ACCENT_H, border_color=LINE2,
                        checkbox_width=16, checkbox_height=16, corner_radius=4, border_width=1
                        ).pack(anchor="w", padx=18, pady=(12, 4))
        orow = ctk.CTkFrame(c3, fg_color="transparent")
        orow.pack(fill="x", padx=18, pady=(0, 10))
        self.opt_label = ctk.CTkLabel(orow, text="", font=F(11), text_color=MUTED, anchor="w", justify="left",
                                      wraplength=230)
        self.opt_label.pack(side="left", fill="x", expand=True)
        ghost_button(orow, "Options…", self.open_run_options, width=84).pack(side="right")
        self.run_btn = accent_button(c3, "Run analysis", self.run_batch, height=38)
        self.run_btn.pack(fill="x", padx=18)
        self.progress = ctk.CTkProgressBar(c3, height=6, corner_radius=4, progress_color=ACCENT, fg_color=BORDER)
        self.progress.set(0)
        self.progress.pack(fill="x", padx=18, pady=(12, 16))

        # stats — Percival .tiles (one bordered strip, divided)
        tiles = card(page)
        tiles.pack(fill="x", pady=18)
        self.stat = {}
        for i, (key, cap) in enumerate((("N", "Reports analysed"), ("Likely", "Likely"),
                                        ("Possible", "Possible"), ("Unlikely", "Unlikely"))):
            tiles.grid_columnconfigure(i * 2, weight=1, uniform="t")
            if i:
                ctk.CTkFrame(tiles, width=1, height=20, fg_color=BORDER, corner_radius=0).grid(row=0, column=i * 2 - 1,
                                                                                   sticky="ns", pady=1)
            t = ctk.CTkFrame(tiles, fg_color="transparent")
            t.grid(row=0, column=i * 2, sticky="nsew", padx=18, pady=12)
            num = ctk.CTkLabel(t, text="—", font=F(24, "bold"), height=30,
                               text_color=TEXT if key == "N" else CLS_FG[key])
            num.pack(anchor="w")
            sub = ctk.CTkLabel(t, text=cap, font=F(12), text_color=MUTED, height=16)
            sub.pack(anchor="w")
            self.stat[key] = (num, sub, cap)

        # what happened in the last run: read, analysed, failed, needs review (never hidden)
        sumc = card(page)
        sumc.pack(fill="both", expand=True)
        ctk.CTkLabel(sumc, text="Last run", font=F(15, "bold"), text_color=TEXT).pack(anchor="w", padx=18,
                                                                                      pady=(14, 4))
        self.status = ctk.CTkLabel(sumc, text="Nothing run yet. Ctrl+O choose reports · Ctrl+R run.", font=F(12),
                                   text_color=MUTED, anchor="w", justify="left", wraplength=1000)
        self.status.pack(fill="x", padx=18)
        hline(sumc, pady=(8, 0))
        self.run_summary = ThemedText(sumc, mono=True, size=11, state="disabled", height=8)
        self.run_summary.pack(fill="both", expand=True, padx=4, pady=(0, 6))
        self._mode_changed(save=False)

    # ------------------------------------------------------------ explore page
    def _page_explore(self, page, hdr):
        self.explore_count = ctk.CTkLabel(hdr, text="", font=F(12), text_color=MUTED)
        self.explore_count.pack(side="right")
        res = card(page)
        res.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(res, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(14, 10))
        ctk.CTkLabel(bar, text="Results", font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.filter_seg = seg(bar, ["All", *CLASSES], command=self._set_filter)
        self.filter_seg.set("All")
        self.filter_seg.pack(side="left", padx=16)
        self.search = entry(bar, placeholder_text="Search MRN, accession or concept…", width=300, height=32)
        self.search.pack(side="right")
        self.search.bind("<KeyRelease>", lambda e: self._fill_tree())
        hline(res)
        cols = ("MRN", "Accession", "Report date", "Classification", "Score", "Source", "Concepts found")
        frame, self.tree = make_tree(res, cols, (110, 110, 110, 110, 60, 230, 420))
        frame.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        for c in cols:
            self.tree.heading(c, text=c, command=lambda c=c: self._sort(c))
        self.tree.bind("<Double-1>", self._open_report)
        self.tree.bind("<Return>", self._open_report)
        self.tree.bind("<Control-c>", self._copy_ids)
        hline(res)
        ctk.CTkLabel(res, text="Double-click (or Enter) to read a report with its highlighted evidence · Ctrl+C copies "
                     "the selected MRNs · Ctrl+F search. Patient timelines and size follow-up are in the Excel "
                     "results (Patients, Follow-up, Timeline sheets).", font=F(12), text_color=MUTED, anchor="w",
                     justify="left", wraplength=1000).pack(fill="x", padx=18, pady=8)

    # ------------------------------------------------------------ single report page
    def _page_single(self, page, hdr):
        accent_button(hdr, "Analyze   Ctrl+Enter", self.analyze_one, width=180).pack(side="right")
        ghost_button(hdr, "Clear", lambda: self.try_in.delete("1.0", "end"), width=70).pack(side="right", padx=8)
        self.try_pill = ctk.CTkLabel(hdr, text="", font=F(12, "bold"), corner_radius=11, height=24, width=10,
                                     fg_color="transparent")
        self.try_pill.pack(side="right", padx=10)

        grid = ctk.CTkFrame(page, fg_color="transparent")
        grid.pack(fill="both", expand=True)
        grid.grid_columnconfigure((0, 1), weight=1, uniform="g")
        grid.grid_rowconfigure(0, weight=3)
        grid.grid_rowconfigure(1, weight=2)

        a = card(grid)
        a.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        ctk.CTkLabel(a, text="Report text", font=F(13, "bold"), text_color=INK2).pack(anchor="w", padx=18, pady=(12, 4))
        hline(a)
        self.try_in = ThemedText(a, undo=True)
        self.try_in.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self.try_in.bind("<Control-Return>", lambda e: (self.analyze_one(), "break")[1])

        b = card(grid)
        b.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        lg = ctk.CTkFrame(b, fg_color="transparent")
        lg.pack(fill="x", padx=18, pady=(12, 4))
        ctk.CTkLabel(lg, text="Highlighted", font=F(13, "bold"), text_color=INK2).pack(side="left")
        ctk.CTkLabel(lg, text=" negated ", font=F(12), text_color=HL_NEG).pack(side="right", padx=2)
        for (bg, fg), txt in ((HL_UNC, "uncertain / history"), (HL_AFF, "counted")):
            ctk.CTkLabel(lg, text=f"  {txt}  ", font=F(12, "bold"), fg_color=bg, text_color=fg, corner_radius=6,
                         height=22).pack(side="right", padx=3)
        hline(b)
        self.try_view = ThemedText(b, state="disabled")
        self.try_view.pack(fill="both", expand=True, padx=4, pady=(0, 8))

        c = card(grid)
        c.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(14, 0))
        self.try_expl = ThemedText(c, mono=True, state="disabled")
        self.try_expl.pack(fill="both", expand=True, padx=4, pady=6)

    # ------------------------------------------------------------ validate page
    def _page_validate(self, page, hdr):
        self.val_save_btn = ghost_button(hdr, "Save validation report", self.save_validation, width=180,
                                         state="disabled")
        self.val_save_btn.pack(side="right")

        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x")
        top.grid_columnconfigure((0, 1), weight=1, uniform="v")
        a = card(top)
        a.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        step_title(a, 1, "Create a blinded review sample",
                   "Random, stratified sample of the last run (50 Likely · 50 Possible · 100 Unlikely),\n"
                   "shuffled, without Accio's answer. An expert fills the label column.")
        ghost_button(a, "Create review sample…", self.make_review_sample).pack(anchor="w", padx=18, pady=16)
        b = card(top)
        b.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        step_title(b, 2, "Load the expert labels",
                   "Any Excel/CSV with an MRN or accession column and a label column\n"
                   "(1/0, yes/no, positive/negative). The review sample works as-is.")
        bb = ctk.CTkFrame(b, fg_color="transparent")
        bb.pack(anchor="w", padx=18, pady=16)
        ghost_button(bb, "Load labels…", self.load_labels).pack(side="left")
        self.rater2_btn = ghost_button(bb, "Load second reviewer…", self.load_second_rater, state="disabled")
        self.rater2_btn.pack(side="left", padx=8)
        # 1.9: these did not fit in the half-width card (clipped or off screen); they get their own row
        c3 = card(page)
        c3.pack(fill="x", pady=(14, 0))
        step_title(c3, 3, "Disagreements, reference standard, learning",
                   "With two reviewers: send the disagreements for adjudication, load the decisions, then choose "
                   "the reference standard. Nothing is decided automatically.")
        bb = ctk.CTkFrame(c3, fg_color="transparent")
        bb.pack(anchor="w", padx=18, pady=(10, 16))
        self.adjud_btn = ghost_button(bb, "Disagreements for adjudication…", self.save_adjudication,
                                      state="disabled")
        self.adjud_btn.pack(side="left", padx=(0, 8))
        self.adjimp_btn = ghost_button(bb, "Load adjudication…", self.load_adjudication, state="disabled")
        self.adjimp_btn.pack(side="left", padx=(0, 8))
        self.ref_btn = ghost_button(bb, "Reference standard…", self.choose_reference, state="disabled")
        self.ref_btn.pack(side="left", padx=(0, 8))
        self.learn_btn = ghost_button(bb, "Learn weights → new profile", self.learn_profile, state="disabled")
        self.learn_btn.pack(side="left")

        res = card(page)
        res.pack(fill="both", expand=True, pady=(14, 0))
        bar = ctk.CTkFrame(res, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(14, 6))
        ctk.CTkLabel(bar, text="Agreement with the reference standard", font=F(15, "bold"),
                     text_color=TEXT).pack(side="left")
        self.val_mode = seg(bar, ["Likely = positive", "Likely or Possible = positive"],
                            command=lambda _: self._show_validation())
        self.val_mode.set("Likely = positive")
        self.val_mode.pack(side="right")
        self.val_w = ctk.CTkSwitch(bar, text="Correct for sampling", font=F(12), text_color=TEXT,
                                   progress_color=ACCENT, command=self._show_validation)
        self.val_w.select()
        self.val_w.pack(side="right", padx=16)
        self.val_note = ctk.CTkLabel(res, text="Run an analysis, then load expert labels to see the statistics.",
                                     font=F(12), text_color=MUTED, anchor="w", justify="left")
        self.val_note.pack(fill="x", padx=18)
        tiles = ctk.CTkFrame(res, fg_color="transparent")
        tiles.pack(fill="x", padx=18, pady=14)
        self.val_tiles = {}
        for i, k in enumerate(("Sensitivity", "Specificity", "PPV", "NPV", "Kappa")):
            tiles.grid_columnconfigure(i, weight=1, uniform="vt")
            t = card(tiles)
            t.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 10, 0))
            n = ctk.CTkLabel(t, text="—", font=F(24, "bold"), text_color=TEXT, height=30)
            n.pack(anchor="w", padx=16, pady=(12, 0))
            c = ctk.CTkLabel(t, text=k if k != "Kappa" else "κ, Accio vs reference", font=F(12), text_color=MUTED, height=16)
            c.pack(anchor="w", padx=16)
            ci = ctk.CTkLabel(t, text="", font=F(11), text_color=MUTED, height=16)
            ci.pack(anchor="w", padx=16, pady=(0, 12))
            self.val_tiles[k] = (n, ci)
        cm = ctk.CTkFrame(res, fg_color="transparent")
        cm.pack(anchor="w", padx=18, pady=(0, 16))
        ctk.CTkLabel(cm, text="", width=150).grid(row=0, column=0)
        for j, h in enumerate(("Reference +", "Reference −")):
            ctk.CTkLabel(cm, text=h, font=F(12), text_color=MUTED, width=120).grid(row=0, column=j + 1)
        self.cm_cells = {}
        for i, (h, keys) in enumerate((("Accio +", ("TP", "FP")), ("Accio −", ("FN", "TN")))):
            ctk.CTkLabel(cm, text=h, font=F(12), text_color=MUTED, width=150, anchor="e").grid(row=i + 1, column=0,
                                                                                            padx=10)
            for j, k in enumerate(keys):
                good = k in ("TP", "TN")
                cell = ctk.CTkLabel(cm, text=f"{k}\n—", font=F(14, "bold"), width=120, height=56, corner_radius=8,
                                    fg_color=CLS_PILL["Likely"] if good else _tint("bad", p=0.14),
                                    text_color=CLS_FG["Likely"] if good else _t("bad"))
                cell.grid(row=i + 1, column=j + 1, padx=3, pady=3)
                self.cm_cells[k] = cell

    def make_review_sample(self):
        if not self.results:
            return messagebox.showwarning(APP_NAME, "Run an analysis first (Import & Process).")
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=f"Accio review sample {datetime.now():%Y-%m-%d}.xlsx")
        if not p:
            return
        has_mrn = any(str(r.meta.get("MRN") or "").strip() for r in self.results)
        unit, per = ("patient" if has_mrn else "report"), {"Likely": 50, "Possible": 50, "Unlikely": 100}
        import secrets as _secrets             # 1.8.8 F14: a new random draw each time; the seed is recorded in the
        seed = _secrets.randbelow(10 ** 9)     # design (key file), so the draw can be reproduced from it
        sample = review_sample(self.results, per, seed=seed, unit=unit, policy=self._policy())
        design = sampling_design(self.results, sample, per, seed, unit, self._policy())
        deid = bool(run_options().get("review_deid", True))         # 1.8.8 Q6: redaction ON by default
        pv = review_privacy_preview(sample, self.results, self._policy(), unit, deid)
        flags = ", ".join(f"{n} {c}" for c, n in sorted(pv["flags"].items())) or "none"
        if not messagebox.askyesno(
                APP_NAME, "Privacy review before creating the reviewer workbook\n\n"
                f"Reports shown to the reviewer: {pv['reports']}\n"
                f"Rule-based redaction of names, IDs, contacts, addresses, dates of birth: "
                f"{'ON' if deid else 'OFF (text as written; turn it on in Run options)'}\n"
                "Report dates: shown (not shifted)\n"
                f"Possible identifiers still flagged by the automated check: {flags}\n\n"
                "Automated checks are imperfect. Next you decide, passage by passage, what happens to every flagged "
                "text (redact, edit, or keep with a reason); your decisions are recorded in the key file. The workbook "
                "is pseudonymised, not certified de-identified.\n\nContinue?"):
            return
        items = review_privacy_items(sample, self.results, self._policy(), unit, deid)
        privacy = self.privacy_review(items) if items else {"decisions": {}, "acknowledged_by": ""}
        if privacy is None:
            return
        given = simpledialog.askstring(
            APP_NAME, "Who will review? Names or initials, separated by commas.\nEach reviewer gets their OWN "
            "workbook (a second review must never be a copy of the first).",
            initialvalue=load_settings().get("reviewers") or "Reviewer 1", parent=self)
        if given is None:
            return
        try:
            names = reviewer_names([x for x in given.split(",") if x.strip()] or [""])
        except ReviewExportError as e:
            return messagebox.showerror(APP_NAME, f"The review sample was NOT created.\n\n{e}")
        save_settings(reviewers=", ".join(names))
        wbs = reviewer_paths(p, names)
        kdir = load_settings().get("key_dir") or None
        kp = key_path_for(p, kdir)
        warn = key_location_warnings(kp, p)
        if warn and not messagebox.askyesno(
                APP_NAME, "Where the key file will be saved:\n" + str(kp) + "\n\n• " + "\n• ".join(warn)
                + "\n\nThe key file links review codes to MRNs. Choose another keys folder in Settings, or press Yes "
                "to save it there anyway."):
            return
        existing = [x.name for x in (*wbs, kp) if x.exists()]
        if existing and not messagebox.askyesno(
                APP_NAME, "These files already exist:\n\n• " + "\n• ".join(existing) + "\n\nReplace BOTH? An "
                "existing key file is the only link between review codes and patients for any workbook already sent "
                "to a reviewer; once replaced, those labels can no longer be matched.\n\nChoose No to keep them "
                "and pick another name."):
            return
        try:
            out = export_review(sample, p, design, self.results, self._policy(),
                                profile=self.current_profile(), deid=deid,
                                overwrite=bool(existing), key_path=kp, reviewers=names, privacy_review=privacy)
            _p, key_path = out
        except ReviewExportLocked as e:       # 1.8.8 F11: name the file; nothing about re-running the analysis
            return messagebox.showerror(APP_NAME, f"The review sample was NOT created.\n\n{e}")
        except ReviewExportIncomplete as e:    # files may be on disk in an unsafe state: say exactly what to do
            return messagebox.showerror(APP_NAME, f"The review sample export did NOT complete.\n\n{e}")
        except ReviewExportError as e:        # refused on purpose: nothing was written, nothing to open
            return messagebox.showerror(APP_NAME, "The review sample was NOT created (no file was written).\n\n"
                                        f"Reason: {e}\n\nCorrect what the reason describes (for a disk or "
                                        "permission problem: free space or choose another folder; for a sample "
                                        "problem: run the analysis again and check the duplicate policy in Run "
                                        "options), then press “Create review sample…” again.")
        unit = ("patients (all their eligible reports grouped for one patient-level label)" if has_mrn
                else "reports")
        extra = ""
        if getattr(out, "previous_dir", None):
            extra += f"\n\nThe files you replaced were kept in\n“{out.previous_dir}”."
        if getattr(out, "cleanup_error", None):
            messagebox.showwarning(APP_NAME, "The review sample was saved, but clean-up failed:\n\n"
                                   + out.cleanup_error)
        if len(wbs) > 1:
            extra = "\n\nOne workbook per reviewer:\n" + "\n".join(f"• {w.name}" for w in wbs) + extra
        messagebox.showinfo(APP_NAME, f"Review sample of {len(sample)} {unit} saved.\n\n"
                                      f"Accio's own answers (the key file) were saved separately to\n“{key_path}”"
                                      " — keep that file away from the reviewer." + extra + "\n\n"
                                      "The reviewer sees review codes (RV-0001…), not MRNs; the key file holds "
                                      "the crosswalk. The 'Protocol' sheet says how to decide each patient's "
                                      "label (1 / 0 / I).\n\n"
                                      "Give it to the expert reviewer. When the label column is filled,\n"
                                      "come back here and press “Load labels…”.")
        open_path(p if len(wbs) == 1 else str(wbs[0].parent))

    def load_labels(self):
        if not self.results:
            return messagebox.showwarning(APP_NAME, "Run an analysis first (Import & Process).")
        p = filedialog.askopenfilename(title="Expert labels", filetypes=[("Spreadsheets", "*.xlsx *.csv")])
        if p:
            LabelsDialog(self, p, self._labels_loaded)

    def _policy(self):
        from .eligibility import DEFAULT_POLICY, POLICIES
        v = (getattr(self, "run_info", None) or {}).get("Duplicate policy (research analyses)", DEFAULT_POLICY)
        return v if v in POLICIES else DEFAULT_POLICY

    def _labels_loaded(self, labels, key, unknown, design="Unknown", design_id="", workbook=None, states=None):
        """Labels from a reviewer workbook. A workbook with review codes (mapping digest on its About sheet) is
        only accepted with ITS key file (translate_verified); otherwise the import is refused and nothing -
        labels, validation results, saved files - changes."""
        from .research import (DESIGN_ACCIO, MAPPING_DIGEST, KeyMismatchError, provenance, read_design,
                               translate_states, translate_verified)
        workbook = workbook or {}
        coded = bool(workbook.get(MAPPING_DIGEST))
        prov, key_design = None, None

        def refuse(why):
            messagebox.showerror(APP_NAME, "The labels were NOT loaded; nothing was changed.\n\n" + why)

        if design == DESIGN_ACCIO or coded:
            kp = filedialog.askopenfilename(title="Key file of this review sample (… Accio key (do not share).xlsx)",
                                            filetypes=[("Excel", "*.xlsx")])
            if not kp:
                if coded:
                    return refuse("This reviewer workbook shows review codes (RV-…). Its key file is needed to "
                                  "know which patient each code is; choose the key file saved with it.")
                prov = {"verified": False, "reasons": ["no key file given"]}
            else:
                try:
                    d = read_design(kp)
                except Exception as e:     # noqa: BLE001 - unreadable key: refused when codes need it
                    if coded:
                        return refuse(f"The key file could not be read: {e}")
                    d = None
                    prov = {"verified": False, "reasons": [f"key file could not be read: {e}"]}
                if d is not None:
                    try:
                        labels = translate_verified(labels, d, {**workbook, "Design ID": design_id})
                        states = translate_states(states, d, {**workbook, "Design ID": design_id}) if states \
                            else None
                    except KeyMismatchError as e:
                        return refuse(f"{e}")
                    key_design = d
                    prov = provenance(d, self.results, self._policy(), labels, design_id, states)
            if design == DESIGN_ACCIO and not prov["verified"]:
                messagebox.showwarning(APP_NAME, "The labels could not be verified as Accio's review sample of "
                                       "this analysis:\n\n• " + "\n• ".join(prov["reasons"]) +
                                       "\n\nResults will be shown unweighted (labelled cases only).")
            if design != DESIGN_ACCIO:
                prov = None
        if states is None:
            states = {"labels": dict(labels), "indeterminate": set(), "conflicting": set(), "unrecognised": set(),
                      "repeated": 0}
        pinfo = self._profile_guard(labels, key)
        if pinfo is None:
            return
        self.val = validate(self.results, labels, key, self._policy(), design, prov, states=states)
        self.val["profile provenance"] = pinfo
        self.ref_labels = None
        self.val["unknown"] = unknown
        self.labels1 = labels
        # reviewer 1 as loaded: the second reviewer is verified against the SAME key and units
        self.rater1 = {"key": key, "key_design": key_design, "design_id": design_id, "coded": coded,
                       "workbook": workbook, "states": states or {"labels": dict(labels), "indeterminate": set(),
                                                                  "conflicting": set(), "unrecognised": set(),
                                                                  "repeated": 0},
                       "design": design, "prov": prov}
        # 1.8.8 F3: with one reviewer the reference standard is that reviewer, and the report says so
        from .reference import REF_SINGLE
        self.rater2_states, self.adjudication, self.reference_choice = None, None, REF_SINGLE
        self.val["reference"] = {"Reference standard": REF_SINGLE}
        for n in ("adjud_btn", "adjimp_btn", "ref_btn"):
            b = self.__dict__.get(n)
            if b is not None:
                b.configure(state="disabled")
        self.val_save_btn.configure(state="normal")
        self.rater2_btn.configure(state="normal")
        self.learn_btn.configure(state="normal")
        self._autosave()
        self._show_validation()

    def _show_validation(self):
        if not self.val:
            return
        op = "strict" if self.val_mode.get().startswith("Likely =") else "lenient"
        weighted = bool(self.val_w.get()) and (op + "_w") in self.val
        m = self.val[op + "_w" if weighted else op]
        status = self.val.get(op + "_w_status", {}) if weighted else {}
        for k, (n, ci) in self.val_tiles.items():
            if k == "Kappa":
                n.configure(text="—" if m[k] != m[k] else f"{m[k]:.2f}")
                ci.configure(text="")
            else:
                p, lo, hi = m[k]
                n.configure(text="—" if p != p else f"{p:.0%}")
                ci.configure(text="" if p != p else ("95% CI not estimable" if status.get(k) else
                                                       f"95% CI {lo:.0%}–{hi:.0%}"))
        for k, cell in self.cm_cells.items():
            cell.configure(text=f"{k}\n{m[k]:,.0f}" if weighted else f"{k}\n{m[k]}")
        self.val_note.configure(text=f"{self.val['matched']} of {self.val['labels']} labelled reports matched by "
                                     f"{self.val['key']}"
                                     + (f" · {self.val['unknown']} labels not recognised (left out)"
                                        if self.val.get("unknown") else "")
                                     + f" · {len(self.val['errors'])} disagreements to review"
                                     + self._label_counts_text()
                                     + ("\nCorrected for the stratified sample: estimates for the whole cohort "
                                        "(counts = estimated cases; 95 % CI by bootstrap)." if weighted else
                                        ("\n" + self.val["weighted_note"] if self.val.get("weighted_note")
                                         and self.val_w.get() else ""))
                                     + self._ir_text()
                                     + ("\nReference standard: " + self.val["reference"]["Reference standard"]
                                        if self.val.get("reference") else ""))

    def _label_counts_text(self):
        lc = (self.val or {}).get("label counts")
        if not lc:
            return ""
        return "\nReference labels: " + " · ".join(f"{v} {k.split(' (')[0].lower()}" for k, v in lc.items()
                                                    if not isinstance(v, str)) + (
            "" if isinstance(lc.get("Missing (sampled, no answer)"), int) else " · missing: not known (no design)")

    def _ir_text(self):
        ir = self.val.get("inter_rater") if self.val else None
        if not ir:
            return ""
        if "table" not in ir:
            k = next((v for n, v in ir.items() if n.startswith("Reviewer 1 vs")), float("nan"))
            return f"\nInter-rater: {ir['n']} reports labelled by both · κ = " + ("—" if k != k else f"{k:.2f}")
        k3, k2 = ir["3-category kappa"][0], ir["binary kappa"][0]
        f = lambda v: "—" if v != v else f"{v:.2f}"
        return (f"\nInter-rater ({ir['units']} units): {ir['3-category n']} answered by both · 3-category κ = "
                f"{f(k3)} · binary κ = {f(k2)} (n = {ir['binary n (both positive or negative)']}) · missing "
                f"R1 {ir['Missing labels (reviewer 1)']}, R2 {ir['Missing labels (reviewer 2)']} · "
                f"{len(ir['disagreements'])} for adjudication"
                + "".join(f"\n{n} CI: {st}" for n, st in ir.get("interval status", {}).items() if st))

    def load_second_rater(self):
        p = filedialog.askopenfilename(title="Second reviewer's labels", filetypes=[("Spreadsheets", "*.xlsx *.csv")])
        if p:
            LabelsDialog(self, p, self._rater2_loaded)

    def _rater2_loaded(self, labels, key, unknown, design="Unknown", design_id="", workbook=None, states=None):
        """Second reviewer: accepted only through the same verified identity path as reviewer 1 (same key file,
        same Design ID and review mapping), compared over the design's review units by internal ID."""
        from .research import (KeyMismatchError, MAPPING_DIGEST, duplicate_submission, norm_id, rater_agreement,
                               translate_states)
        r1 = self.__dict__.get("rater1")

        def refuse(why):
            messagebox.showerror(APP_NAME, "The second reviewer's labels were NOT compared; nothing was "
                                           "changed.\n\n" + why)
        if not r1 or not self.val:
            return refuse("Load the first reviewer's labels first.")
        workbook = workbook or {}
        if key != r1["key"]:
            return refuse(f"Match both reviewers by the same identifier ({r1['key']}).")
        states = states or {"labels": dict(labels), "indeterminate": set(), "conflicting": set(),
                            "unrecognised": set(), "repeated": 0}
        coded2 = bool(workbook.get(MAPPING_DIGEST))
        if r1["coded"] != coded2:
            return refuse("One workbook shows review codes and the other does not: they are not two copies of "
                          "the same review sample.")
        why = duplicate_submission(r1.get("workbook") or {}, workbook)
        if why:
            return refuse(why)
        if (r1["design_id"] or design_id) and design_id != r1["design_id"]:
            return refuse(f"The second workbook belongs to design {design_id or '(none)'}, the first to "
                          f"{r1['design_id'] or '(none)'}.")
        ids2 = [norm_id(x) for x in workbook.get("ids", [])]
        if len(ids2) != len(set(ids2)):
            return refuse("The second workbook lists a review ID more than once.")
        if r1["key_design"] is not None:
            try:                               # the key of reviewer 1 must also be the key of this workbook
                states = translate_states(states, r1["key_design"], {**workbook, "Design ID": design_id})
            except KeyMismatchError as e:
                return refuse(str(e))
            units = list(r1["key_design"].get("sampled", []))
        elif r1["coded"]:
            return refuse("The first reviewer's labels were loaded without a verified key file.")
        else:                                  # legacy MRN workbooks: the units are the IDs listed in both
            ids1 = [norm_id(x) for x in r1["workbook"].get("ids", [])]
            if set(ids1) != set(ids2):
                return refuse(f"The two workbooks list different review IDs ({len(set(ids1) - set(ids2))} only in "
                              f"the first, {len(set(ids2) - set(ids1))} only in the second).")
            units = ids1 or sorted(set(r1["states"]["labels"]) | set(states["labels"]))
        ag = rater_agreement(r1["states"], states, units)
        # Accio vs each reviewer (binary, units both reviewers labelled 1/0), as before
        old = inter_rater(self.results, r1["states"]["labels"], states["labels"], key, self._policy())
        ag["accio"] = {k: v for k, v in old.items() if k.startswith("Accio")}
        ag["notes2"], ag["notes1"] = workbook.get("notes", {}), (r1["workbook"] or {}).get("notes", {})
        self.val["inter_rater"] = ag
        self.rater2_states = states
        # 1.8.8 F3: two reviewers -> the reference standard must be chosen explicitly (never silently reviewer 1)
        self.adjudication, self.reference_choice = None, None
        self.val["reference"] = {"Reference standard": "NOT CHOSEN - choose it (Reference standard…) before "
                                                       "saving the validation report"}
        for n in ("adjud_btn", "adjimp_btn", "ref_btn"):   # plain lookup: Tk's __getattr__ would recurse
            b = self.__dict__.get(n)
            if b is not None:
                b.configure(state="normal")
        self._show_validation()

    def _profile_guard(self, labels, key):
        """1.8.8 F9: a learned profile is never validated on its own training patients. Returns the provenance
        record for the report, or None after telling the user why validation was refused."""
        from .research import profile_provenance_status, training_overlap
        prof = self.current_profile()
        if prof is None:
            return {}
        st = profile_provenance_status(prof)
        info = {"Profile provenance": st["text"]}
        if st["status"] == "verified":
            ov = training_overlap(prof, self.results, labels, key, self._policy())
            if ov["checked"] and ov["overlap"]:
                messagebox.showerror(APP_NAME, f"Validation refused; nothing was changed.\n\n{ov['overlap']} of the "
                                               f"{ov['validation patients']} patients in these labels were used to "
                                               f"learn the profile “{prof.name}”. Validate a learned profile only on "
                                               "patients it was not trained on (a separate labelled sample).")
                return None
            info["Training / validation overlap"] = ("none (0 shared patients, checked with salted patient hashes)"
                                                     if ov["checked"] else f"not checked: {ov['reason']}")
        elif st["status"] == "unverified":
            info["Training / validation overlap"] = "unknown (unverified learned profile)"
        return info

    def privacy_review(self, items):
        """Passage-level review of every flagged passage (PrivacyReviewDialog). None = cancelled."""
        dlg = PrivacyReviewDialog(self, items)
        self.wait_window(dlg)
        return dlg.result

    def set_reference(self, choice):
        """Recompute validation against the chosen reference standard (Q4). Returns True when applied."""
        from .reference import reference_states, reference_table
        from .research import DESIGN_ACCIO, provenance
        r1 = self.__dict__.get("rater1")
        if not r1:
            return False
        ag = (self.val or {}).get("inter_rater")
        table = reference_table(ag, self.__dict__.get("adjudication")) if ag and "per_unit" in ag else None
        try:
            st, disc = reference_states(choice, r1["states"], self.__dict__.get("rater2_states"), table,
                                        bool(self.__dict__.get("adjudication")))
        except ValueError as e:
            messagebox.showerror(APP_NAME, f"The reference standard was not changed.\n\n{e}")
            return False
        labels = dict(st["labels"])
        pinfo = self._profile_guard(labels, r1["key"])
        if pinfo is None:
            return False
        prov = r1.get("prov")
        if r1.get("key_design") is not None and r1.get("design") == DESIGN_ACCIO:
            prov = provenance(r1["key_design"], self.results, self._policy(), labels, r1["design_id"], st)
        val = validate(self.results, labels, r1["key"], self._policy(), r1.get("design", "Unknown"), prov, states=st)
        val["unknown"] = (self.val or {}).get("unknown", 0)
        if ag:
            val["inter_rater"] = ag
        if self.__dict__.get("adjudication_id"):
            disc["Adjudication ID"] = self.adjudication_id
        val["reference"], val["reference_table"] = disc, table
        val["profile provenance"] = pinfo
        self.val, self.reference_choice, self.ref_labels = val, choice, labels
        self._autosave()
        self._show_validation()
        return True

    def choose_reference(self):
        from .reference import CHOICES
        if self.__dict__.get("rater2_states") is None:
            return messagebox.showinfo(APP_NAME, "With one reviewer, the reference standard is that reviewer's labels.")
        ReferenceDialog(self, CHOICES, self.reference_choice, self.set_reference)

    def load_adjudication(self):
        """Import a completed adjudication workbook (verified, all-or-nothing; reference.import_adjudication)."""
        from .reference import ADJ_ID, AdjudicationError, adjudication_units, import_adjudication
        from .research import norm_id, review_codes
        ag = (self.val or {}).get("inter_rater")
        if not ag or "per_unit" not in ag:
            return messagebox.showwarning(APP_NAME, "Load both reviewers first.")
        kd = self.rater1.get("key_design")
        codes = review_codes(kd) if kd else {}
        inv = {norm_id(v): k for k, v in codes.items()}
        p = filedialog.askopenfilename(title="Completed adjudication workbook", filetypes=[("Excel", "*.xlsx")])
        if not p:
            return
        expected = [inv.get(norm_id(k), k) if codes else k for k in adjudication_units(ag)]
        try:
            res = import_adjudication(p, self.rater1.get("design_id", ""), expected)
        except AdjudicationError as e:
            return messagebox.showerror(APP_NAME, str(e))
        self.adjudication = {norm_id(codes[c]) if codes else c: v for c, v in res["decisions"].items()}
        self.adjudication_id = res[ADJ_ID]
        n = sum(v["status"] == "adjudicated" for v in self.adjudication.values())
        messagebox.showinfo(APP_NAME, f"Adjudication {res[ADJ_ID]} imported and verified: {n} unit(s) decided, "
                                      f"{len(self.adjudication) - n} left unresolved (not counted as negative).\n\n"
                                      "Choose “Adjudicated reference” under Reference standard to validate against "
                                      "it. The reviewers' original labels are kept.")
        if self.reference_choice:
            self.set_reference(self.reference_choice)

    def save_adjudication(self):
        ag = (self.val or {}).get("inter_rater")
        if not ag or "table" not in ag:
            return messagebox.showwarning(APP_NAME, "Load both reviewers first.")
        from .research import norm_id, review_codes
        kd = self.rater1.get("key_design")
        inv = {norm_id(v): k for k, v in review_codes(kd).items()} if kd else None
        if inv is not None and any(norm_id(k) not in inv for k in ag["disagreements"]):
            return messagebox.showerror(APP_NAME, "The adjudication workbook was NOT saved: a review unit has no "
                                                  "review code in the key file (internal IDs are never written).")
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile="Accio adjudication.xlsx")
        if not p:
            return
        from .reference import adjudication_units
        try:
            out = export_adjudication(ag, p, (lambda k: inv[norm_id(k)]) if inv is not None else (lambda k: k),
                                      self.rater1.get("design_id", ""),
                                      ag.get("notes1"), ag.get("notes2"), overwrite=True)
        except (ReviewExportError, OSError) as e:
            return messagebox.showerror(APP_NAME, f"The adjudication workbook was NOT saved.\n\n{e}")
        flags = getattr(out, "privacy_flags", 0)
        messagebox.showinfo(APP_NAME, f"{len(adjudication_units(ag))} units listed for adjudication. Nothing was "
                                      "decided automatically."
                            + (f"\n\nThe reviewers' notes copied into it contain {flags} possible identifier(s) "
                               "flagged by the automated check: read the notes before sharing the workbook."
                               if flags else ""))
        open_path(p)

    def learn_profile(self):
        prof = self.current_profile()
        if self.__dict__.get("rater2_states") is not None and not self.__dict__.get("reference_choice"):
            return messagebox.showerror(APP_NAME, "Choose the reference standard first (Reference standard…): the "
                                                  "learned profile records which labels it was trained on.")
        labels = self.__dict__.get("ref_labels") or self.labels1
        ref = (self.val or {}).get("reference", {}).get("Reference standard", "")
        try:
            d, summary = learn_weights(self.results, labels, self.val["key"], prof, self._policy(),
                                       label_source=ref, design_id=(self.__dict__.get("rater1") or {}).get(
                                           "design_id", ""))
        except ValueError as e:
            return messagebox.showwarning(APP_NAME, str(e))
        path = profiles_dir() / (safe_filename(d["name"]) + ".json")
        Profile.from_dict(d).save(path)
        self.load_profiles(path)
        messagebox.showinfo(APP_NAME, f"Saved a new profile “{d['name']}” from {summary['n']} labelled reports "
                                      f"({summary['positives']} positive).\n\n"
                                      + "\n".join(f"{n}: {o:+g} → {w:+g}" for n, o, w in summary["weights"])
                                      + f"\n\nLikely ≥ {summary['likely']:g} · Possible ≥ {summary['possible']:g}\n\n"
                                      + (f"Cross-validated by patient ({summary['cv']['folds']} folds): sensitivity "
                                         f"{summary['cv']['Sensitivity']:.2f}, specificity "
                                         f"{summary['cv']['Specificity']:.2f}.\n\n" if summary['cv'].get('folds')
                                         else summary['cv'].get('note', '') + "\n\n")
                                      + "Your original profile is unchanged. Re-run the analysis with the new profile "
                                      "and validate it on a DIFFERENT labelled sample before reporting it.")

    def save_validation(self):
        prof = self.current_profile()
        if not self.val or not prof:
            return
        if self.__dict__.get("rater2_states") is not None and not self.__dict__.get("reference_choice"):
            return messagebox.showerror(APP_NAME, "The validation report was NOT saved.\n\nTwo reviewers are "
                                        "loaded: choose the reference standard first (Reference standard…): "
                                        "reviewer 1, reviewer 2, agreed labels only, or the adjudicated reference.")
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=f"Accio validation {datetime.now():%Y-%m-%d}.xlsx")
        if p:
            try:
                export_validation(self.val, prof, p)
                open_path(p)
            except PermissionError:
                messagebox.showerror(APP_NAME, "Cannot write the file — is it open in Excel?")

    # ------------------------------------------------------------ methods page
    def _page_projects(self, page, hdr):
        top = card(page)
        top.pack(fill="x")
        step_title(top, 1, "Current project")
        self.proj_info = ctk.CTkLabel(top, text="", font=ctk.CTkFont(family=MONO, size=12), text_color=TEXT,
                                      anchor="w", justify="left")
        self.proj_info.pack(fill="x", padx=18, pady=(8, 4))
        bf = ctk.CTkFrame(top, fg_color="transparent")
        bf.pack(anchor="w", padx=18, pady=(6, 16))
        accent_button(bf, "New project", self.new_project, width=130).pack(side="left")
        ghost_button(bf, "Open project…", self.open_project, width=130).pack(side="left", padx=8)
        ghost_button(bf, "Save project", self.save_project, width=120).pack(side="left")
        ghost_button(bf, "Save project as…", self.save_project_as, width=140).pack(side="left", padx=8)
        st = card(page)
        st.pack(fill="x", pady=(18, 0))
        step_title(st, 2, "Where Accio keeps things")
        self.where_info = ctk.CTkLabel(st, text="", font=F(12), text_color=MUTED, anchor="w", justify="left",
                                       wraplength=1000)
        self.where_info.pack(fill="x", padx=18, pady=(8, 4))
        ghost_button(st, "Key files folder…", self.choose_key_dir, width=160).pack(anchor="w", padx=18,
                                                                                  pady=(6, 16))
        how = card(page)
        how.pack(fill="both", expand=True, pady=(18, 0))
        step_title(how, 3, "How a study runs in Accio")
        ctk.CTkLabel(how, font=F(12), text_color=INK2, anchor="w", justify="left", text=(
            "1  Import & Process — choose a search profile, choose a spreadsheet (map its columns) or a folder of "
            "documents, run.\n"
            "2  Explore Cohort — search, filter and read every report and the evidence behind its classification.\n"
            "3  Research & Validation — create a blinded review sample, collect expert labels (one workbook per "
            "reviewer), compare, adjudicate, choose the reference standard.\n"
            "4  Export & Reports — open the Excel results, save the validation report, copy the methods paragraph.\n"
            "Save the project at any point; with “Remember last session” on, Accio reopens where you stopped."
        )).pack(fill="x", padx=18, pady=(8, 16))

    def _update_project_info(self):
        if not self.__dict__.get("proj_info"):
            return
        n = len(self.results)
        pats = len({str(r.meta.get("MRN")).strip().upper() for r in self.results if r.meta.get("MRN")})
        prof = self.current_profile()
        lines = [f"Project file   {self.__dict__.get('project_path') or 'not saved yet'}",
                 f"Profile        {prof.name if prof else '—'}",
                 f"Reports from   {self.in_path.get() or '—'}",
                 f"Results        {f'{n:,} reports · {pats:,} patients' if n else 'none yet (Import & Process)'}",
                 f"Excel results  {self.last_output or '—'}",
                 f"Validation     {'expert labels loaded' if self.__dict__.get('rater1') else 'no labels loaded'}"]
        self.proj_info.configure(text="\n".join(lines))
        from .transact import default_keys_dir
        self.where_info.configure(text=(
            f"Key files (review code → MRN; keep private): {load_settings().get('key_dir') or default_keys_dir()}\n"
            f"Last session (restored at start): {session_dir() / AUTOSAVE_NAME}\n"
            f"Search profiles: {profiles_dir()}\n"
            "Everything stays on this computer; nothing is sent anywhere."))
        if self.__dict__.get("export_info"):
            ok = bool(self.last_output and Path(self.last_output).exists())
            self.export_info.configure(text=(f"{self.last_output}" if ok else
                                             "No Excel results yet: run an analysis (Import & Process)."))
            self.open_btn.configure(state="normal" if ok else "disabled")
            self.folder_btn.configure(state="normal" if ok else "disabled")

    def new_project(self):
        if self.results and not messagebox.askyesno(
                APP_NAME, "Start a new project?\n\nThe current results stay in their saved project file and Excel "
                "file, but are cleared from the window. Save the project first if you have not."):
            return
        self.results, self.last_output, self.val, self.project_path = [], None, None, None
        for k in ("rater1", "rater2_states", "adjudication", "reference_choice", "ref_labels", "run_info",
                  "run_summary_lines"):
            self.__dict__.pop(k, None)
        for k in CLASSES:
            num, sub, cap = self.stat[k]
            num.configure(text="—")
            sub.configure(text=cap)
        self.stat["N"][0].configure(text="—")
        self.status.configure(text="New project. Choose a profile and your reports, then run.")
        self._set_summary([])
        self.out_path.set("")
        self.out_label.configure(text="  Choose where to save", text_color=MUTED)
        self._fill_tree()
        self._autosave()
        self._update_project_info()
        self.show_page("Import & Process")

    def _page_export(self, page, hdr):
        a = card(page)
        a.pack(fill="x")
        step_title(a, 1, "Analysis results (Excel)",
                   "Results, Patients, Follow-up and Timeline, Not analysed, Exclusions, Run info, Profile used.")
        self.export_info = ctk.CTkLabel(a, text="", font=F(12), text_color=TEXT, anchor="w", justify="left")
        self.export_info.pack(fill="x", padx=18, pady=(8, 0))
        bf = ctk.CTkFrame(a, fg_color="transparent")
        bf.pack(anchor="w", padx=18, pady=(8, 16))
        self.open_btn = ghost_button(bf, "Open Excel results", lambda: open_path(self.last_output), width=160,
                                     state="disabled")
        self.open_btn.pack(side="left")
        self.folder_btn = ghost_button(bf, "Show in folder", lambda: open_path(str(Path(self.last_output).parent)),
                                       width=130, state="disabled")
        self.folder_btn.pack(side="left", padx=8)
        b = card(page)
        b.pack(fill="x", pady=(18, 0))
        step_title(b, 2, "Validation report",
                   "Accuracy, agreement, the reference standard used and the provenance of the labels.")
        ghost_button(b, "Save validation report…", self.save_validation, width=190).pack(anchor="w", padx=18,
                                                                                        pady=(8, 16))
        c = card(page)
        c.pack(fill="both", expand=True, pady=(18, 0))
        bar = ctk.CTkFrame(c, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(14, 0))
        ctk.CTkLabel(bar, text="Methods paragraph (active profile)", font=F(15, "bold"),
                     text_color=TEXT).pack(side="left")
        accent_button(bar, "Copy paragraph", self._copy_methods, width=150).pack(side="right")
        self.methods = ThemedText(c, size=12, spacing2=5, padx=26, pady=20)
        self.methods.pack(fill="both", expand=True, padx=4, pady=4)

    def _update_methods(self, prof):
        self.methods.configure(state="normal")
        self.methods.delete("1.0", "end")
        if prof:
            self.methods.insert("end", "Text classification\n", "h1")
            self.methods.insert("end", methods_text(prof) + "\n\n")
            self.methods.insert("end", "Profile concepts\n", "h1")
            for c in prof.concepts:
                self.methods.insert("end", f"{c.name}  ({c.weight:+g})\n")
                self.methods.insert("end", "    " + ", ".join(c.terms) + "\n", "muted")
        self.methods.configure(state="disabled")

    def _copy_methods(self):
        prof = self.current_profile()
        if prof:
            self.clipboard_clear()
            self.clipboard_append(methods_text(prof))
            messagebox.showinfo(APP_NAME, "Methods paragraph copied to the clipboard.")

    # ------------------------------------------------------------ profiles
    def load_profiles(self, select: Path | None = None):
        self.profile_paths = {}
        for p in sorted(profiles_dir().glob("*.json")):
            try:
                self.profile_paths[Profile.load(p).name] = p
            except Exception:
                self.profile_paths[f"⚠ {p.name} (invalid)"] = p
        names = list(self.profile_paths)
        self.profile_menu.configure(values=names or ["(no profiles)"])
        chosen = next((n for n, p in self.profile_paths.items() if select and p == select), None)
        if chosen:
            self.profile_var.set(chosen)
        elif self.profile_var.get() not in names:
            self.profile_var.set(names[0] if names else "(no profiles)")
        self._profile_changed()

    def current_profile(self) -> Profile | None:
        p = self.profile_paths.get(self.profile_var.get())
        if not p:
            return None
        try:
            return Profile.load(p)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Could not read profile {p.name}:\n{e}")
            return None

    def _profile_changed(self):
        self._show_run_options()
        prof = self.current_profile()
        if prof:
            self.profile_desc.configure(text=f"{prof.description[:170]}\n\n{len(prof.concepts)} concepts  ·  "
                                             f"Likely ≥ {prof.likely_threshold:g}  ·  Possible ≥ {prof.possible_threshold:g}")
            save_settings(profile=str(self.profile_paths[self.profile_var.get()]))
        else:
            self.profile_desc.configure(text="No profile yet — press New.")
        self._update_methods(prof)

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
        if p and messagebox.askyesno(APP_NAME, f"Delete profile “{self.profile_var.get()}”?"):
            p.unlink(missing_ok=True)
            self.load_profiles()

    # ------------------------------------------------------------ input / output
    def _is_table(self):
        return self.mode.get().startswith("Excel")

    def _mode_changed(self, save=True):
        if self._is_table():
            self.map_label.pack(fill="x", padx=18, pady=(8, 0))
            self.map_btn.pack(fill="x", padx=18, pady=(8, 16), side="bottom")
        else:
            self.map_label.pack(fill="x", padx=18, pady=(8, 0))
            self.map_btn.pack_forget()
        if save:
            self.in_path.set("")
            save_settings(mode_v2=self.mode.get())
        self._update_source_label()

    def _update_source_label(self):
        p = self.in_path.get()
        self.in_label.configure(text=f"  {short_path(Path(p).name if self._is_table() else p, 34)}" if p
                                else "  No file chosen")
        if self._is_table():
            if p and self.mapping:
                lines = [f"{label:<17}→ {self.mapping[k]}" for k, label, _ in ROLES if k in self.mapping]
                if self.mapping.get("Also search"):
                    lines.append(f"{'Also searched':<17}→ {', '.join(self.mapping['Also search'])}")
                if self.mapping.get("Keep"):
                    lines.append(f"{'Kept in export':<17}→ {len(self.mapping['Keep'])} column(s)")
                if self.mapping.get("Filters"):
                    lines.append(f"{'Filters':<17}→ {describe_filters(self.mapping['Filters'])}")
                self.map_label.configure(text="\n".join(lines), text_color=TEXT)
            else:
                self.map_label.configure(text="Choose a spreadsheet, then map which column\nholds the MRN and "
                                              "the report text.", text_color=MUTED)
        elif p:
            pf = self.__dict__.get("patient_folders", False)
            self.map_label.configure(
                text=("Patients  → one subfolder per patient\nDates     → year-first date in file name" if pf else
                      "Patients  → NOT identified (no patient folders)\n"
                      "            reports cannot be grouped by patient"),
                text_color=TEXT if pf else _t("bad"))
        else:
            self.map_label.configure(text="Choose a folder. Best layout: one subfolder\nper patient (named by MRN), "
                                          "file names\nstarting with the date (2023-05-01 …).", text_color=MUTED)

    def browse_input(self):
        if not self._is_table():
            p = filedialog.askdirectory(title="Choose the folder with reports")
            if not p:
                return
            self.in_path.set(p)
            subs = [d for d in Path(p).iterdir() if d.is_dir() and not d.name.startswith(".")]
            self.patient_folders = bool(subs) and messagebox.askyesno(
                APP_NAME, f"This folder has {len(subs)} subfolder(s), e.g. “{subs[0].name}”.\n\n"
                "Is each subfolder ONE PATIENT, named by the patient's MRN?\n\n"
                "Yes: reports are grouped by patient (folder name = MRN) for patient-level results and "
                "timelines.\nNo: every document is analysed on its own, without a patient.") if subs else False
        else:
            p = filedialog.askopenfilename(title="Choose spreadsheet",
                                           filetypes=[("Spreadsheets", "*.xlsx *.xlsm *.csv"), ("All", "*.*")])
            if not p:
                return
            self.in_path.set(p)
            self.sheet = None
            self.open_mapper()
        save_settings(last_input=p)
        if not self.out_path.get():
            base = Path(p).parent if Path(p).is_file() else Path(p)
            self._set_output(str(base / f"Accio results {datetime.now():%Y-%m-%d %H%M}.xlsx"))
        self._update_source_label()

    def open_run_options(self):
        RunOptionsDialog(self, list(getattr(self, "profile_paths", {})), self.profile_var.get(),
                         lambda o: self._show_run_options())

    def _show_run_options(self):
        if hasattr(self, "opt_label"):
            self.opt_label.configure(text=describe_run_options(run_options(), self.profile_var.get()))

    def open_mapper(self):
        p = self.in_path.get()
        if not p or not Path(p).is_file():
            return messagebox.showwarning(APP_NAME, "Choose a spreadsheet first.")
        try:
            ColumnMapper(self, p, self.sheet, self.mapping, self._mapping_done)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Could not open spreadsheet:\n{e}")

    def _mapping_done(self, mapping, sheet):
        self.mapping, self.sheet = mapping, sheet
        save_settings(mapping=mapping)
        self._update_source_label()

    def _set_output(self, p):
        self.out_path.set(p)
        self.out_label.configure(text=f"  {short_path(Path(p).name, 34)}", text_color=TEXT)

    def browse_output(self):
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=Path(self.out_path.get() or "Accio results.xlsx").name)
        if p:
            self._set_output(p)

    # ------------------------------------------------------------ running
    def run_batch(self):
        prof = self.current_profile()
        src, out = self.in_path.get().strip(), self.out_path.get().strip()
        if not prof:
            return messagebox.showwarning(APP_NAME, "Choose or create a search profile first.")
        if not src or not Path(src).exists():
            return messagebox.showwarning(APP_NAME, "Choose your reports first (step 2).")
        if self._is_table() and not {"MRN", "Report text"} <= set(self.mapping):
            return self.open_mapper()
        if not out:
            return messagebox.showwarning(APP_NAME, "Choose where to save the Excel file.")
        self.run_btn.configure(state="disabled", text="Working…")
        self.open_btn.configure(state="disabled")
        self.progress.set(0)
        self.status.configure(text="Reading reports…")
        opts = run_options()
        extra = []
        for n in opts.get("also", []):
            if n != prof.name and n in self.profile_paths:
                try:
                    extra.append(Profile.load(self.profile_paths[n]))
                except Exception:
                    pass
        args = (prof, self._is_table(), src, out, dict(self.mapping), self.sheet, self.include_text.get(),
                opts, extra)
        threading.Thread(target=self._worker, args=args, daemon=True).start()

    def _worker(self, prof, is_table, src, out, mapping, sheet, inc, opts=None, extra=()):
        opts = opts or dict(RUN_DEFAULTS)
        try:
            t0 = datetime.now()
            mode = {"Remove": "remove", "Mark": "mark"}.get(opts["dups"], "keep")
            prep = prepare_reports(src, is_table, mapping if is_table else {}, sheet,
                                   dup_mode=mode, patient_folders=self.__dict__.get("patient_folders", False))
            reports, removed, flow = prep.reports, prep.removed, prep.flow
            if not reports:
                raise ValueError("No reports could be analysed in the selected input."
                                 + (f"\n{len(prep.problems)} document(s) could not be read (scanned, empty, "
                                    "password-protected or failed)." if prep.problems else ""))

            def prog(i, n):
                if i % 25 == 0 or i == n:
                    self._ui(self._progress, i, n)

            results = analyze_many(reports, prof, prog)
            for k, xp in enumerate(extra, 1):
                self._ui(lambda k=k, xp=xp: self.status.configure(
                    text=f"Running extra profile {k} of {len(extra)}: {xp.name}…"))
                for r, rep in zip(results, reports):
                    x = analyze(rep[2], xp)
                    r.others[xp.name] = {"class": x.classification, "score": x.score}
            results, inc_info = guard_incomplete(results, prep.problems)
            prep.info.update(inc_info)
            flow["unreadable"] = len(prep.problems)
            self._ui(lambda: self.status.configure(text="Writing Excel file…"))
            run_info = {"Input": src, "Input type": "spreadsheet" if is_table else "folder of files",
                        "Input SHA-256": sha256_file(src), "Sheet": sheet or "",
                        "Column mapping": ", ".join(f"{k} = {v}" for k, v in mapping.items()
                                                    if k in dict((r[0], 1) for r in ROLES)) if is_table else "",
                        "Empty reports skipped": "n/a"}
            if is_table:
                run_info.update({
                    "Header row": mapping.get("Header row", 1) or "none",
                    "Also searched": ", ".join(mapping.get("Also search", [])) or "none",
                    "Columns kept": ", ".join(mapping.get("Keep", [])) or "none",
                    "Filters": describe_filters(mapping.get("Filters")) or "none",
                    "Empty reports skipped": flow["empty"],
                    "Reports excluded by filters": flow["filtered"]})
            run_info.update(prep.info)
            run_info["Duplicate policy (research analyses)"] = opts.get("policy", "exclude_confirmed")
            try:
                export(results, prof, out, include_text=inc, run_info=run_info, removed=removed, flow=flow,
                       problems=prep.problems,
                       deid=opts["deid"], pseudonymize=opts.get("pseudo", False), stable_pct=opts["stable_pct"], followup=opts["followup"])
                self.run_info, self.inc_text = run_info, inc
            except PermissionError:
                raise PermissionError(f"Cannot write {out}.\nIs the file open in Excel? Close it and try again.")
            secs = (datetime.now() - t0).total_seconds()
            self.run_summary_lines = run_summary(results, flow, prep.problems, removed)
            self._ui(self._done, results, out, secs)
        except MemoryError:
            traceback.print_exc()
            self._ui(self._failed, MemoryError(
                "The computer ran out of memory on this file.\n"
                "Close other programs, turn off 'Include report text', or split the sheet and try again."))
        except Exception as e:
            traceback.print_exc()
            self._ui(self._failed, e)

    def _progress(self, i, n):
        self.progress.set(i / max(n, 1))
        self.status.configure(text=f"Analysed {i:,} of {n:,} reports…")

    def _reset_run(self):
        self.run_btn.configure(state="normal", text="Run analysis")

    def _set_summary(self, lines):
        self.run_summary.configure(state="normal")
        self.run_summary.delete("1.0", "end")
        self.run_summary.insert("end", "\n".join(lines))
        self.run_summary.configure(state="disabled")

    def _done(self, results, out, secs, opened=None):
        self.results, self.last_output = results, out
        self._reset_run()
        n = len(results)
        self.stat["N"][0].configure(text=f"{n:,}")
        for k in CLASSES:
            c = sum(r.classification == k for r in results)
            num, sub, cap = self.stat[k]
            num.configure(text=f"{c:,}")
            sub.configure(text=f"{cap}  ·  {100 * c / max(n, 1):.1f} %")
        if opened is None:
            self.status.configure(text=f"Done — {n:,} reports in {secs:.1f} s · Excel results saved to {out}. "
                                       "Read the summary below, then Explore Cohort.")
        lines = self.__dict__.get("run_summary_lines") or run_summary(results)
        self._set_summary(lines)
        self._fill_tree()
        self._autosave()
        self._update_project_info()

    # ------------------------------------------------------------ keyboard
    def _bind_shortcuts(self):
        keys = {"<Control-o>": lambda: (self.show_page("Import & Process"), self.browse_input()),
                "<Control-r>": self.run_batch, "<F5>": self.run_batch,
                "<Control-s>": self.save_project,
                "<Control-f>": lambda: (self.show_page("Explore Cohort"), self.search.focus_set())}
        for i, (name, *_r) in enumerate(self.PAGES, 1):
            keys[f"<Control-Key-{i}>"] = lambda n=name: self.show_page(n)
        for k, fn in keys.items():
            self.bind(k, lambda e, fn=fn: (fn(), "break")[1])

    def _copy_ids(self, _e=None):
        ids = [self.tree.set(k, "MRN") for k in self.tree.selection()]
        if ids:
            self.clipboard_clear()
            self.clipboard_append("\n".join(ids))
            self.status.configure(text=f"Copied {len(ids)} MRN(s) to the clipboard.")
        return "break"

    # ------------------------------------------------------------ projects
    def _project_extra(self):
        return {"last_output": self.last_output, "input": self.in_path.get(), "mapping": self.mapping,
                "run_info": self.__dict__.get("run_info") or {},
                "run_summary": self.__dict__.get("run_summary_lines") or [],
                "patient_folders": self.__dict__.get("patient_folders", False),
                "project_path": str(self.__dict__.get("project_path") or "")}

    def choose_key_dir(self):
        """Q3: key files (review code -> MRN) are kept in their own folder, Documents/Accio/keys by default."""
        from .transact import default_keys_dir
        cur = load_settings().get("key_dir") or str(default_keys_dir())
        d = filedialog.askdirectory(title="Folder for key files (they contain MRNs)", initialdir=cur)
        if not d:
            return
        warn = key_location_warnings(Path(d) / "x.xlsx")
        if warn and not messagebox.askyesno(APP_NAME, "• " + "\n• ".join(warn) + "\n\nUse this folder anyway?"):
            return
        save_settings(key_dir=d)
        messagebox.showinfo(APP_NAME, f"Key files will be saved in\n“{d}”.")

    def _autosave_toggled(self):
        on = bool(self.autosave_sw.get())
        save_settings(autosave=on)
        if not on:                                   # off = also forget what was stored
            try:
                (session_dir() / AUTOSAVE_NAME).unlink(missing_ok=True)
            except OSError:
                pass

    def _autosave(self):
        if not self.autosave_sw.get():
            return
        try:
            save_project(session_dir() / AUTOSAVE_NAME, self.results, self.current_profile(), self._project_extra())
        except Exception:
            traceback.print_exc()

    def save_project(self):
        """Save to the project's own file; the first time, ask where (Save project as…)."""
        p = self.__dict__.get("project_path")
        if not p or not self.results:
            return self.save_project_as()
        try:
            save_project(p, self.results, self.current_profile(), self._project_extra())
        except OSError as e:
            return messagebox.showerror(APP_NAME, f"The project was NOT saved.\n\n{e}")
        self.status.configure(text=f"Project saved to {p}")
        self._update_project_info()

    def save_project_as(self):
        if not self.results:
            return messagebox.showwarning(APP_NAME, "Nothing to save yet — run an analysis first.")
        p = filedialog.asksaveasfilename(defaultextension=".accio", filetypes=[("Accio project", "*.accio")],
                                         initialfile=f"Accio project {datetime.now():%Y-%m-%d}.accio")
        if p:
            self.project_path = p
            try:
                save_project(p, self.results, self.current_profile(), self._project_extra())
            except OSError as e:
                self.project_path = None
                return messagebox.showerror(APP_NAME, f"The project was NOT saved.\n\n{e}")
            self.status.configure(text=f"Project saved to {p}")
            self._update_project_info()

    def open_project(self, path=None, quiet=False):
        p = path or filedialog.askopenfilename(filetypes=[("Accio project", "*.accio")])
        if not p:
            return
        try:
            data = load_project(p)
        except Exception as e:
            if not quiet:
                messagebox.showerror(APP_NAME, f"Cannot open project:\n{e}")
            return
        if not data["results"]:
            return
        # the run details travel with the project: the duplicate policy of the research analyses, the summary
        self.run_info = data.get("run_info") or {}
        self.run_summary_lines = data.get("run_summary") or None
        self.patient_folders = bool(data.get("patient_folders"))
        self.project_path = (data.get("project_path") or None) if quiet else p
        for k in ("rater1", "rater2_states", "adjudication", "reference_choice", "ref_labels"):
            self.__dict__.pop(k, None)
        self.val = None
        self._done(data["results"], data.get("last_output"), 0, opened=True)
        saved_prof = (data.get("profile") or {}).get("name")
        cur = self.current_profile()
        if saved_prof and cur and saved_prof != cur.name and not quiet:
            messagebox.showwarning(APP_NAME, f"This project was analysed with the profile “{saved_prof}”, but the "
                                   f"active profile is “{cur.name}”.\n\nThe saved results are shown as analysed. "
                                   "Choose the same profile before creating a review sample or learning weights.")
        self.status.configure(text=f"{'Restored last session' if quiet else 'Opened project'} — "
                                   f"{len(data['results']):,} reports (saved {data.get('saved', '')}, profile "
                                   f"“{(data.get('profile') or {}).get('name', '?')}”). Double-click a row to read it.")

    def _failed(self, e):
        self._reset_run()
        self.status.configure(text="Failed.")
        messagebox.showerror(APP_NAME, str(e))

    def _set_filter(self, v):
        self.cls_filter = v
        self._fill_tree()

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        q = self.search.get().strip().lower()
        for i, r in enumerate(self.results):
            if self.cls_filter != "All" and r.classification != self.cls_filter:
                continue
            concepts = ", ".join(f"{k} ({v:+g})" for k, v in r.found.items())
            vals = (r.meta.get("MRN") or "(no MRN)", r.meta.get("Accession", ""), r.meta.get("Report date", ""),
                    r.classification, f"{r.score:g}", r.source or r.report_id, concepts)
            if q and not any(q in str(v).lower() for v in vals):
                continue
            self.tree.insert("", "end", iid=str(i), values=vals, tags=(r.classification,))
        if self.__dict__.get("explore_count"):
            shown = len(self.tree.get_children())
            self.explore_count.configure(text=f"{shown:,} of {len(self.results):,} reports shown" if self.results
                                         else "No results yet: run an analysis (Import & Process).")

    def _sort(self, c):
        desc = getattr(self, "_sort_state", None) != (c, True)     # click again to reverse
        self._sort_state = (c, desc)
        items = [(self.tree.set(k, c), k) for k in self.tree.get_children("")]
        try:
            items.sort(key=lambda t: float(t[0] or "-inf"), reverse=desc)
        except ValueError:
            items.sort(key=lambda t: t[0].lower(), reverse=desc)
        for idx, (_, k) in enumerate(items):
            self.tree.move(k, "", idx)

    def _open_report(self, _evt):
        sel = self.tree.selection()
        if not sel:
            return
        r = self.results[int(sel[0])]
        win = ctk.CTkToplevel(self, fg_color=BG)
        set_window_icon(win)
        win.title(f"{APP_NAME} – {r.meta.get('MRN', r.report_id)}")
        win.geometry("960x760")
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 10))
        ctk.CTkLabel(head, text=f"MRN {r.meta['MRN']}" if r.meta.get("MRN") else r.report_id, font=F(19, "bold"),
                     text_color=TEXT).pack(side="left")
        pill(head, r.classification, f"{r.classification} · {r.score:g}").pack(side="left", padx=14)
        meta = "   ·   ".join(f"{k}: {v}" for k, v in r.meta.items() if k != "MRN" and v) or r.source
        ctk.CTkLabel(win, text=meta, font=F(12), text_color=MUTED).pack(anchor="w", padx=24)
        a = card(win)
        a.pack(fill="both", expand=True, padx=24, pady=12)
        t = ThemedText(a)
        t.pack(fill="both", expand=True, padx=6, pady=6)
        show_highlighted(t, r)
        b = card(win)
        b.pack(fill="x", padx=24, pady=(0, 20))
        e = ThemedText(b, mono=True, height=9)
        e.pack(fill="both", expand=True, padx=6, pady=6)
        show_explanation(e, r)

    def analyze_one(self):
        prof = self.current_profile()
        if not prof:
            return messagebox.showwarning(APP_NAME, "Choose or create a search profile first.")
        r = analyze(self.try_in.get("1.0", "end-1c"), prof, "pasted")
        show_highlighted(self.try_view, r)
        self.try_pill.configure(text=f"  {r.classification} · {r.score:g}  ", fg_color=CLS_PILL[r.classification],
                                text_color=CLS_FG[r.classification])
        show_explanation(self.try_expl, r)


def _setup_crash_log():
    """The windowed exe has no console (sys.stderr is None), so errors vanished and the app just closed.
    Send them to %LOCALAPPDATA%\\Accio\\accio.log instead, including hard crashes (faulthandler)."""
    import faulthandler
    try:
        d = session_dir()
        d.mkdir(parents=True, exist_ok=True)
        log = open(d / "accio.log", "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    if sys.stderr is None:
        sys.stderr = log
    if sys.stdout is None:
        sys.stdout = log
    log.write(f"\n--- Accio started {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
    faulthandler.enable(file=log)

    def hook(*a):
        traceback.print_exception(*a, file=log)
    sys.excepthook = hook
    threading.excepthook = lambda args: traceback.print_exception(
        args.exc_type, args.exc_value, args.exc_traceback, file=log)


def main():
    _setup_crash_log()
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SelimTarabeah.Accio.1")
        except Exception:
            pass
    ctk.set_default_color_theme("blue")
    AccioApp().mainloop()


if __name__ == "__main__":
    main()
