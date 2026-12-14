"""Accio desktop app — modern interface built with CustomTkinter."""
from __future__ import annotations

import json
import os
import shutil
import sys
import queue
import threading
import traceback
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from . import __version__
from .engine import F_HISTORICAL, F_HISTORY_SECTION, F_PROBABLE, F_UNCERTAIN, Profile, analyze, analyze_many
from .export import export, export_review, export_validation
from .research import inter_rater, learn_weights, parse_label, review_sample, sha256_file, validate
from .project import AUTOSAVE_NAME, load_project, save_project
from . import ai
from .ingest import guess_mapping, read_folder, read_table, sheet_names, table_preview

SHORT_VERSION = ".".join(__version__.split(".")[:2])
APP_NAME = f"Accio v{SHORT_VERSION}"
CLASSES = ("Likely", "Possible", "Unlikely")
ROLES = [("MRN", "MRN", True), ("Report text", "Report text", True),
         ("Accession", "Accession number", False), ("Report date", "Report date", False)]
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
    if result.meta.get("AI verdict"):
        w.insert("end", f"\nAI second reader ({result.meta.get('AI model', '')}): ", "h1")
        w.insert("end", f"{result.meta['AI verdict']} · confidence {result.meta.get('AI confidence', '—')}\n")
        w.insert("end", f"“{result.meta.get('AI evidence', '')}”\n", "muted")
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
        f"as Possible, and otherwise as Unlikely.{req} Where used, a locally run large language model "
        f"(via Ollama, without data leaving the computer) acted as a second reader for reports classified as "
        f"Possible; its verdict was accepted only with a verbatim supporting quote from the report."
    )


def modal(win: ctk.CTkToplevel, master):
    set_window_icon(win)
    win.transient(master)
    win.after(150, lambda: (win.lift(), win.focus_force(), win.grab_set()))


# --------------------------------------------------------------------------- #
# Column mapping screen
# --------------------------------------------------------------------------- #
class ColumnMapper(ctk.CTkToplevel):
    def __init__(self, master, path, sheet, initial, on_done):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Map spreadsheet columns")
        self.geometry("1100x720")
        self.minsize(900, 600)
        self.path, self.on_done = path, on_done
        self.vars = {key: tk.StringVar(value=NONE) for key, _, _ in ROLES}

        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 6))
        ctk.CTkLabel(head, text="Map your columns", font=F(19, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(head, text=f"{Path(path).name}  ·  tell Accio what each column contains. "
                                "MRN and Report text are required.", font=F(13), text_color=MUTED).pack(anchor="w")

        sheets = sheet_names(path)
        self.sheet = tk.StringVar(value=sheet or (sheets[0] if sheets else ""))
        if len(sheets) > 1:
            row = ctk.CTkFrame(head, fg_color="transparent")
            row.pack(anchor="w", pady=(10, 0))
            ctk.CTkLabel(row, text="Sheet", font=F(12), text_color=MUTED).pack(side="left", padx=(0, 8))
            option_menu(row, sheets, self.sheet, lambda _: self._load(None), width=220).pack(side="left")

        roles = card(self)
        roles.pack(fill="x", padx=24, pady=10)
        grid = ctk.CTkFrame(roles, fg_color="transparent")
        grid.pack(fill="x", padx=18, pady=16)
        self.menus, self.samples = {}, {}
        for i, (key, label, req) in enumerate(ROLES):
            c = (i % 2) * 3
            r = i // 2
            ctk.CTkLabel(grid, text=label + ("  *" if req else "  (optional)"), font=F(13, "bold" if req else "normal"),
                         text_color=TEXT if req else MUTED, anchor="w", width=190).grid(row=r * 2, column=c, sticky="w",
                                                                                     pady=(6, 0))
            m = option_menu(grid, [NONE], self.vars[key], lambda _v, k=key: self._changed(), width=240)
            m.grid(row=r * 2, column=c + 1, sticky="w", padx=(0, 30), pady=(6, 0))
            self.menus[key] = m
            s = ctk.CTkLabel(grid, text="", font=F(11), text_color=MUTED, anchor="w", width=420)
            s.grid(row=r * 2 + 1, column=c, columnspan=2, sticky="w", pady=(0, 4))
            self.samples[key] = s

        prev = card(self)
        prev.pack(fill="both", expand=True, padx=24)
        ctk.CTkLabel(prev, text="Preview (first rows)", font=F(13, "bold"), text_color=TEXT).pack(
            anchor="w", padx=18, pady=(14, 6))
        self.prev_holder = ctk.CTkFrame(prev, fg_color="transparent")
        self.prev_holder.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        self.tree = None

        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", padx=24, pady=16)
        accent_button(bot, "Use these columns", self._ok, width=200).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=100).pack(side="right", padx=10)
        self.err = ctk.CTkLabel(bot, text="", text_color=("#B91C1C", "#F87171"), font=F(12))
        self.err.pack(side="left")

        self._load(initial)
        style_ttk(self)
        modal(self, master)

    def _load(self, initial):
        try:
            self.header, self.data = table_preview(self.path, self.sheet.get() or None, n=8)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Could not read spreadsheet:\n{e}", parent=self)
            return
        guess = guess_mapping(self.header, self.data)
        if initial and all(v in self.header for v in initial.values()):
            guess = initial
        for key, _, req in ROLES:
            self.menus[key].configure(values=([] if req else [NONE]) + self.header)
            self.vars[key].set(guess.get(key, NONE if not req else (self.header[0] if self.header else NONE)))
        if self.tree is not None:
            self.tree.master.destroy()
        frame, self.tree = make_tree(self.prev_holder, self.header, [max(110, min(360, 9 * len(h) + 40))
                                                                   for h in self.header], height=8)
        frame.pack(fill="both", expand=True)
        for i, row in enumerate(self.data):
            self.tree.insert("", "end", values=[v.replace("\n", " ")[:200] for v in row])
        style_ttk(self)
        self._changed()

    def _changed(self):
        role_of = {}
        for key, label, _ in ROLES:
            v = self.vars[key].get()
            if v in self.header:
                role_of.setdefault(v, []).append(label)
                i = self.header.index(v)
                sample = next((r[i] for r in self.data if r[i]), "")
                sample = sample.replace("\n", " ")
                self.samples[key].configure(text=f"e.g.  {sample[:70]}{'…' if len(sample) > 70 else ''}")
            else:
                self.samples[key].configure(text="")
        for h in self.header:
            txt = f"{h}  ▸ {', '.join(role_of[h]).upper()}" if h in role_of else h
            self.tree.heading(h, text=txt)
            self.tree.column(h, width=max(self.tree.column(h, "width"), 8 * len(txt) + 30))
        dup = [h for h, r in role_of.items() if len(r) > 1]
        self.err.configure(text=f"“{dup[0]}” is used for more than one role." if dup else "")

    def _ok(self):
        m = {k: self.vars[k].get() for k, _, _ in ROLES if self.vars[k].get() in self.header}
        if "MRN" not in m or "Report text" not in m:
            self.err.configure(text="Please choose the MRN column and the Report text column.")
            return
        if len(set(m.values())) != len(m):
            self.err.configure(text="Each column can only have one role.")
            return
        self.on_done(m, self.sheet.get() or None)
        self.destroy()


# --------------------------------------------------------------------------- #
# Labels dialog (validation)
# --------------------------------------------------------------------------- #
class LabelsDialog(ctk.CTkToplevel):
    def __init__(self, master, path, on_done):
        super().__init__(master, fg_color=BG)
        self.title(f"{APP_NAME} – Expert labels")
        self.geometry("620x420")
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
        rows = [("Sheet", None), ("Match reports on", None), ("ID column", self.id_col), ("Label column", self.lab_col)]
        for i, (lbl, _v) in enumerate(rows):
            ctk.CTkLabel(g, text=lbl, font=F(13), text_color=MUTED, width=150, anchor="w").grid(row=i, column=0,
                                                                                              sticky="w", pady=5)
        option_menu(g, sheets or [""], self.sheet, lambda _: self._load(), width=300).grid(row=0, column=1)
        seg(g, ["MRN", "Accession"], variable=self.key).grid(row=1, column=1, sticky="w")
        self.id_menu = option_menu(g, [], self.id_col, lambda _: self._count(), width=300)
        self.id_menu.grid(row=2, column=1)
        self.lab_menu = option_menu(g, [], self.lab_col, lambda _: self._count(), width=300)
        self.lab_menu.grid(row=3, column=1)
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
        lab = next((h for h, l in zip(self.header, low) if "label" in l or "reference" in l or "truth" in l
                    or "diagnosis" in l or "outcome" in l), self.header[-1] if self.header else "")
        self.key.set("MRN" if mrn else ("Accession" if acc else "MRN"))
        self.id_col.set(mrn or acc or (self.header[0] if self.header else ""))
        self.lab_col.set(lab)
        self._count()

    def _collect(self):
        from .ingest import _fmt
        if self.id_col.get() not in self.header or self.lab_col.get() not in self.header:
            return {}, 0
        ii, li = self.header.index(self.id_col.get()), self.header.index(self.lab_col.get())
        labels, unknown, conflict = {}, 0, set()
        for r in self.rows:
            k = _fmt(r[ii]) if ii < len(r) else ""
            v = parse_label(_fmt(r[li])) if li < len(r) and r[li] is not None else None
            if not k or (li < len(r) and (r[li] is None or str(r[li]).strip() == "")):
                continue
            if v is None:
                unknown += 1
                continue
            if k in labels and labels[k] != v:
                conflict.add(k)      # same patient labelled both ways: leave out, do not guess
            labels[k] = v
        for k in conflict:
            labels.pop(k, None)
        self.conflicts = len(conflict)
        return labels, unknown

    def _count(self):
        labels, unknown = self._collect()
        pos = sum(labels.values())
        self.info.configure(text=f"{len(labels)} labelled reports · {pos} positive · {len(labels) - pos} negative"
                                 + (f" · {unknown} not recognised (use 1/0 or yes/no)" if unknown else "")
                                 + (f" · {self.conflicts} IDs labelled both yes and no (left out)"
                                    if getattr(self, "conflicts", 0) else ""))

    def _ok(self):
        labels, unknown = self._collect()
        if not labels:
            self.info.configure(text="No usable labels found — check the columns.", text_color=_t("bad"))
            return
        self.on_done(labels, self.key.get(), unknown)
        self.destroy()


# --------------------------------------------------------------------------- #
# Profile editor
# --------------------------------------------------------------------------- #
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
        g.grid_columnconfigure(6, weight=1)

        bot = ctk.CTkFrame(self, fg_color="transparent")
        bot.pack(fill="x", side="bottom", padx=24, pady=16)
        accent_button(bot, "Save profile", self._save, width=180).pack(side="right")
        ghost_button(bot, "Cancel", self.destroy, width=100).pack(side="right", padx=10)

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
        try:
            prof = Profile.from_dict({
                "name": name, "description": self.desc.get(),
                "likely_threshold": float(self.likely.get()), "possible_threshold": float(self.possible.get()),
                "impression_bonus": float(self.bonus.get()), "concepts": self.concepts, "required_groups": groups,
                "fuzzy": bool(self.fuzzy.get()),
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
class AccioApp(ctk.CTk):
    PAGES = (("Analyze", "analyze", "Analyze reports", "Choose a search profile, load your reports and run."),
             ("Single report", "report", "Single report", "Paste one report to test and fine-tune the active profile."),
             ("Validate", "validate", "Validate", "Measure Accio against expert labels — sensitivity, specificity, PPV, κ."),
             ("Methods", "methods", "Methods", "Auto-generated description of the active profile, ready to adapt."))

    def __init__(self):
        self.settings = load_settings()
        ctk.set_appearance_mode(self.settings.get("theme", "dark"))
        super().__init__(fg_color=BG)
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
            getattr(self, "_page_" + name.split()[0].lower())(wrap, right)
            self.pages[name] = outer
        style_ttk(self)
        self.show_page("Analyze")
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
        sb = ctk.CTkFrame(self, width=216, corner_radius=0, fg_color=SIDE)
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
        self.after(50, lambda: (style_ttk(self), self.show_page(getattr(self, "current_page", "Analyze"))))

    # ------------------------------------------------------------ analyze page
    def _page_analyze(self, page, hdr):
        self.open_btn = ghost_button(hdr, "Open Excel results", lambda: open_path(self.last_output), width=150,
                                     state="disabled")
        self.open_btn.pack(side="right")
        self.ai_btn = ghost_button(hdr, "AI second reader…", self.ai_review, width=150, state="disabled")
        self.ai_btn.pack(side="right", padx=(0, 8))
        ghost_button(hdr, "Save project", self.save_project_as, width=110).pack(side="right", padx=(0, 8))
        ghost_button(hdr, "Open project", self.open_project, width=110).pack(side="right", padx=(0, 8))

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
                        ).pack(anchor="w", padx=18, pady=12)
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

        # results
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
        cols = ("MRN", "Accession", "Report date", "Classification", "Score", "AI", "Concepts found")
        frame, self.tree = make_tree(res, cols, (130, 140, 120, 120, 70, 90, 480))
        frame.pack(fill="both", expand=True, padx=6, pady=(0, 4))
        for c in cols:
            self.tree.heading(c, text=c, command=lambda c=c: self._sort(c))
        self.tree.bind("<Double-1>", self._open_report)
        self.tree.bind("<Return>", self._open_report)
        self.tree.bind("<Control-c>", self._copy_ids)
        hline(res)
        self.status = ctk.CTkLabel(res, text="Double-click (or Enter) to read a report · Ctrl+C copies selected MRNs · "
                                        "Ctrl+O open · Ctrl+R run · Ctrl+S save project · Ctrl+F search",
                                   font=F(12), text_color=MUTED, anchor="w")
        self.status.pack(fill="x", padx=18, pady=8)
        self._mode_changed(save=False)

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
        self.learn_btn = ghost_button(bb, "Learn weights → new profile", self.learn_profile, state="disabled")
        self.learn_btn.pack(side="left")

        res = card(page)
        res.pack(fill="both", expand=True, pady=(18, 0))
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
            c = ctk.CTkLabel(t, text=k if k != "Kappa" else "Cohen's κ", font=F(12), text_color=MUTED, height=16)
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
            return messagebox.showwarning(APP_NAME, "Run an analysis first (Analyze page).")
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=f"Accio review sample {datetime.now():%Y-%m-%d}.xlsx")
        if not p:
            return
        sample = review_sample(self.results)
        try:
            _p, key_path = export_review(sample, p)
        except PermissionError:
            return messagebox.showerror(APP_NAME, "Cannot write the file — is it open in Excel?")
        messagebox.showinfo(APP_NAME, f"Review sample of {len(sample)} reports saved.\n\n"
                                      f"Accio's own answers were saved separately to\n“{Path(key_path).name}”"
                                      " — keep that file away from the reviewer.\n\n"
                                      "Give it to the expert reviewer. When the label column is filled,\n"
                                      "come back here and press “Load labels…”.")
        open_path(p)

    def load_labels(self):
        if not self.results:
            return messagebox.showwarning(APP_NAME, "Run an analysis first (Analyze page).")
        p = filedialog.askopenfilename(title="Expert labels", filetypes=[("Spreadsheets", "*.xlsx *.csv")])
        if p:
            LabelsDialog(self, p, self._labels_loaded)

    def _labels_loaded(self, labels, key, unknown):
        self.val = validate(self.results, labels, key)
        self.val["unknown"] = unknown
        self.labels1 = labels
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
        for k, (n, ci) in self.val_tiles.items():
            if k == "Kappa":
                n.configure(text="—" if m[k] != m[k] else f"{m[k]:.2f}")
                ci.configure(text="")
            else:
                p, lo, hi = m[k]
                n.configure(text="—" if p != p else f"{p:.0%}")
                ci.configure(text="" if p != p else f"95% CI {lo:.0%}–{hi:.0%}")
        for k, cell in self.cm_cells.items():
            cell.configure(text=f"{k}\n{m[k]:,.0f}" if weighted else f"{k}\n{m[k]}")
        self.val_note.configure(text=f"{self.val['matched']} of {self.val['labels']} labelled reports matched by "
                                     f"{self.val['key']}"
                                     + (f" · {self.val['unknown']} labels not recognised (left out)"
                                        if self.val.get("unknown") else "")
                                     + f" · {len(self.val['errors'])} disagreements to review"
                                     + ("\nCorrected for the stratified sample: estimates for the whole cohort "
                                        "(counts = estimated cases; 95 % CI by bootstrap)." if weighted else
                                        ("\n" + self.val["weighted_note"] if self.val.get("weighted_note")
                                         and self.val_w.get() else ""))
                                     + self._ir_text())

    def _ir_text(self):
        ir = self.val.get("inter_rater") if self.val else None
        if not ir:
            return ""
        k = next((v for n, v in ir.items() if n.startswith("Reviewer 1 vs")), float("nan"))
        return f"\nInter-rater: {ir['n']} reports labelled by both · κ = " + ("—" if k != k else f"{k:.2f}")

    def load_second_rater(self):
        p = filedialog.askopenfilename(title="Second reviewer's labels", filetypes=[("Spreadsheets", "*.xlsx *.csv")])
        if p:
            LabelsDialog(self, p, self._rater2_loaded)

    def _rater2_loaded(self, labels, key, unknown):
        if key != self.val["key"]:
            return messagebox.showwarning(APP_NAME, f"Match both reviewers by the same identifier "
                                                    f"({self.val['key']}).")
        self.val["inter_rater"] = inter_rater(self.results, self.labels1, labels, key)
        self._show_validation()

    def learn_profile(self):
        prof = self.current_profile()
        try:
            d, summary = learn_weights(self.results, self.labels1, self.val["key"], prof)
        except ValueError as e:
            return messagebox.showwarning(APP_NAME, str(e))
        path = profiles_dir() / (safe_filename(d["name"]) + ".json")
        Profile.from_dict(d).save(path)
        self.load_profiles(path)
        messagebox.showinfo(APP_NAME, f"Saved a new profile “{d['name']}” from {summary['n']} labelled reports "
                                      f"({summary['positives']} positive).\n\n"
                                      + "\n".join(f"{n}: {o:+g} → {w:+g}" for n, o, w in summary["weights"])
                                      + f"\n\nLikely ≥ {summary['likely']:g} · Possible ≥ {summary['possible']:g}\n\n"
                                      "Your original profile is unchanged. Re-run the analysis with the new profile "
                                      "and validate it on a DIFFERENT labelled sample before reporting it.")

    def save_validation(self):
        prof = self.current_profile()
        if not self.val or not prof:
            return
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile=f"Accio validation {datetime.now():%Y-%m-%d}.xlsx")
        if p:
            try:
                export_validation(self.val, prof, p)
                open_path(p)
            except PermissionError:
                messagebox.showerror(APP_NAME, "Cannot write the file — is it open in Excel?")

    # ------------------------------------------------------------ methods page
    def _page_methods(self, page, hdr):
        accent_button(hdr, "Copy paragraph", self._copy_methods, width=150).pack(side="right")
        c = card(page)
        c.pack(fill="both", expand=True)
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
            self.map_label.pack_forget()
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
                self.map_label.configure(text="\n".join(lines), text_color=TEXT)
            else:
                self.map_label.configure(text="Choose a spreadsheet, then map which column\nholds the MRN and "
                                              "the report text.", text_color=MUTED)

    def browse_input(self):
        if not self._is_table():
            p = filedialog.askdirectory(title="Choose the folder with reports")
            if not p:
                return
            self.in_path.set(p)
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
        args = (prof, self._is_table(), src, out, dict(self.mapping), self.sheet, self.include_text.get())
        threading.Thread(target=self._worker, args=args, daemon=True).start()

    def _worker(self, prof, is_table, src, out, mapping, sheet, inc):
        try:
            t0 = datetime.now()
            if is_table:
                reports = list(read_table(src, mapping["Report text"], mapping.get("MRN"), sheet,
                                          mapping.get("Accession"), mapping.get("Report date")))
            else:
                reports = list(read_folder(src))
            if not reports:
                raise ValueError("No reports were found in the selected input.")

            def prog(i, n):
                if i % 25 == 0 or i == n:
                    self._ui(self._progress, i, n)

            results = analyze_many(reports, prof, prog)
            self._ui(lambda: self.status.configure(text="Writing Excel file…"))
            run_info = {"Input": src, "Input type": "spreadsheet" if is_table else "folder of files",
                        "Input SHA-256": sha256_file(src), "Sheet": sheet or "",
                        "Column mapping": ", ".join(f"{k} = {v}" for k, v in mapping.items()) if is_table else "",
                        "Empty reports skipped": "yes (rows with no report text)" if is_table else "n/a"}
            try:
                export(results, prof, out, include_text=inc, run_info=run_info)
                self.run_info, self.inc_text = run_info, inc
            except PermissionError:
                raise PermissionError(f"Cannot write {out}.\nIs the file open in Excel? Close it and try again.")
            secs = (datetime.now() - t0).total_seconds()
            self._ui(self._done, results, out, secs)
        except Exception as e:
            traceback.print_exc()
            self._ui(self._failed, e)

    def _progress(self, i, n):
        self.progress.set(i / max(n, 1))
        self.status.configure(text=f"Analysed {i:,} of {n:,} reports…")

    def _reset_run(self):
        self.run_btn.configure(state="normal", text="Run analysis")

    def _done(self, results, out, secs):
        self.results, self.last_output = results, out
        self._reset_run()
        self.open_btn.configure(state="normal")
        n = len(results)
        self.stat["N"][0].configure(text=f"{n:,}")
        for k in CLASSES:
            c = sum(r.classification == k for r in results)
            num, sub, cap = self.stat[k]
            num.configure(text=f"{c:,}")
            sub.configure(text=f"{cap}  ·  {100 * c / max(n, 1):.1f} %")
        self.status.configure(text=f"Done — {n:,} reports in {secs:.1f} s · saved to {out} · "
                                   "double-click a row to read the report.")
        self._fill_tree()
        self.ai_btn.configure(state="normal")
        self._autosave()

    # ------------------------------------------------------------ keyboard
    def _bind_shortcuts(self):
        keys = {"<Control-o>": lambda: (self.show_page("Analyze"), self.browse_input()),
                "<Control-r>": self.run_batch, "<F5>": self.run_batch,
                "<Control-s>": self.save_project_as,
                "<Control-f>": lambda: (self.show_page("Analyze"), self.search.focus_set())}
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
        return {"last_output": self.last_output, "input": self.in_path.get(), "mapping": self.mapping}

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

    def save_project_as(self):
        if not self.results:
            return messagebox.showwarning(APP_NAME, "Nothing to save yet — run an analysis first.")
        p = filedialog.asksaveasfilename(defaultextension=".accio", filetypes=[("Accio project", "*.accio")],
                                         initialfile=f"Accio project {datetime.now():%Y-%m-%d}.accio")
        if p:
            save_project(p, self.results, self.current_profile(), self._project_extra())
            self.status.configure(text=f"Project saved to {p}")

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
        self._done(data["results"], data.get("last_output"), 0)
        self.open_btn.configure(state="normal" if data.get("last_output") and Path(data["last_output"]).exists()
                                else "disabled")
        self.status.configure(text=f"{'Restored last session' if quiet else 'Opened project'} — "
                                   f"{len(data['results']):,} reports (saved {data.get('saved', '')}, profile "
                                   f"“{(data.get('profile') or {}).get('name', '?')}”). Double-click a row to read it.")

    # ------------------------------------------------------------ AI second reader
    def ai_review(self):
        if getattr(self, "_ai_running", False):          # second click = stop after the current report
            self._ai_stop = True
            self.ai_btn.configure(text="Stopping…", state="disabled")
            return
        prof = self.current_profile()
        host = self.settings.get("ai_host", ai.DEFAULT_HOST)
        want = self.settings.get("ai_model", ai.DEFAULT_MODEL)
        self.status.configure(text="Starting the local AI reader…")
        self.update_idletasks()
        try:
            models = ai.ensure_running(host)
        except FileNotFoundError:
            if messagebox.askyesno(APP_NAME, "The AI second reader needs Ollama, a free program that runs AI "
                                             "models on this computer.\n\nThe Accio installer can install it "
                                             "(tick “Install the local AI reader”), or download it now from "
                                             "ollama.com.\n\nOpen the download page?"):
                import webbrowser
                webbrowser.open("https://ollama.com/download/windows")
            return
        except Exception as e:
            return messagebox.showerror(APP_NAME, f"Could not start the local AI reader:\n{e}")
        if want not in models and not any(m.split(":")[0] == want.split(":")[0] for m in models):
            if messagebox.askyesno(APP_NAME, f"Download the AI model “{want}” now?\n\nAbout 5 GB, one time "
                                             "only. Only the model is downloaded — no report data is sent."):
                self._pull_model(want, host)
            return
        want = self.settings.get("ai_model", ai.DEFAULT_MODEL)
        model = want if want in models else next(m for m in models if m.split(":")[0] == want.split(":")[0])
        n = sum(r.classification == "Possible" for r in self.results)
        if not n:
            return messagebox.showinfo(APP_NAME, "There are no Possible reports to review.")
        if not messagebox.askyesno(APP_NAME, f"Ask the local model “{model}” to read the {n:,} Possible reports?\n\n"
                                             "This can take several seconds per report. Accio's own classification "
                                             "is not changed; the AI verdict is added as extra columns."):
            return
        self._ai_running, self._ai_stop = True, False
        self.ai_btn.configure(text="Stop AI reader")
        self.run_btn.configure(state="disabled")

        def work():
            def prog(i, total):
                self._ui(lambda: self.status.configure(text=f"AI second reader: {i:,} of {total:,}…"))
            try:
                ai.review_many(self.results, prof, model=model, host=host, progress=prog,
                               stop=lambda: self._ai_stop)
                if self.last_output:
                    export(self.results, prof, self.last_output, include_text=getattr(self, "inc_text", True),
                           run_info=getattr(self, "run_info", None))
                self._ui(self._ai_done)
            except Exception as e:
                traceback.print_exc()
                self._ui(self._failed, e)
        threading.Thread(target=work, daemon=True).start()

    def _pull_model(self, model, host):
        self.ai_btn.configure(state="disabled", text="Downloading model…")
        self.progress.set(0)

        def work():
            def prog(done, total, msg):
                if total:
                    self._ui(lambda: (self.progress.set(done / total), self.status.configure(
                        text=f"Downloading AI model {model}: {done / 1e9:.2f} of {total / 1e9:.2f} GB")))
            try:
                ai.pull(model, host, prog)
                self._ui(lambda: (self.ai_btn.configure(state="normal", text="AI second reader…"),
                                  self.status.configure(text=f"AI model {model} ready — press "
                                                             "“AI second reader…” to start.")))
            except Exception as e:
                self._ui(lambda: (self.ai_btn.configure(state="normal", text="AI second reader…"),
                                  messagebox.showerror(APP_NAME, f"Model download failed:\n{e}")))
        threading.Thread(target=work, daemon=True).start()

    def _ai_reset(self):
        self._ai_running = False
        self.ai_btn.configure(state="normal" if self.results else "disabled", text="AI second reader…")
        self.run_btn.configure(state="normal")

    def _ai_done(self):
        self._ai_reset()
        self._fill_tree()
        self._autosave()
        self.status.configure(text="AI second reader finished — see the AI column"
                                   + (" (Excel file updated)." if self.last_output else "."))

    def _failed(self, e):
        self._reset_run()
        if getattr(self, "_ai_running", False):     # the AI button used to stay disabled after an error
            self._ai_reset()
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
            vals = (r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), r.meta.get("Report date", ""),
                    r.classification, f"{r.score:g}", r.meta.get("AI verdict", ""), concepts)
            if q and not any(q in str(v).lower() for v in vals):
                continue
            self.tree.insert("", "end", iid=str(i), values=vals, tags=(r.classification,))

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


def main():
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
