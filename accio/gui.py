"""Accio desktop window (Tkinter, ships with Python on Windows)."""
from __future__ import annotations

import json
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
from .engine import (F_HISTORICAL, F_HISTORY_SECTION, F_UNCERTAIN, Profile, analyze,
                     analyze_many)
from .export import export
from .ingest import read_folder, read_table, sheet_names, table_columns

SHORT_VERSION = ".".join(__version__.split(".")[:2])
APP_NAME = f"Accio v{SHORT_VERSION}"
CLASSES = ("Likely", "Possible", "Unlikely")

# --------------------------------------------------------------------------- #
# Themes
# --------------------------------------------------------------------------- #
PALETTES = {
    "light": dict(
        bg="#EEF1F5", surface="#FFFFFF", surface2="#F6F8FA", border="#D5DAE1", text="#1C2430",
        muted="#66707E", accent="#1F5FAD", accent_hover="#174A87", accent_fg="#FFFFFF",
        header="#14213D", header_fg="#FFFFFF", header_muted="#AFC2DE", badge="#2F80ED",
        select="#D3E3F8", select_fg="#0B1B33",
        likely="#DDF2E3", likely_fg="#1D6B3A", possible="#FFF1C9", possible_fg="#8A6100",
        unlikely="#FFFFFF", unlikely_fg="#55606E",
        hl_aff_bg="#FAD2D2", hl_aff_fg="#8E1B1B", hl_unc_bg="#FFE7A6", hl_unc_fg="#6E5200",
        neg="#9AA1AB", mono_bg="#F3F5F8",
    ),
    "dark": dict(
        bg="#0F141B", surface="#171D26", surface2="#1D2430", border="#2B3442", text="#E3E8EF",
        muted="#8D98A8", accent="#4C8DF0", accent_hover="#6AA2F5", accent_fg="#FFFFFF",
        header="#0A0E14", header_fg="#FFFFFF", header_muted="#7D8DA6", badge="#2F6FD1",
        select="#24406A", select_fg="#FFFFFF",
        likely="#173826", likely_fg="#7EE0A1", possible="#3D3314", possible_fg="#F5CF63",
        unlikely="#171D26", unlikely_fg="#A3ADBB",
        hl_aff_bg="#5C1F26", hl_aff_fg="#FFC2C2", hl_unc_bg="#4A3C10", hl_unc_fg="#FFDF7A",
        neg="#677282", mono_bg="#121820",
    ),
}
FONT = "Segoe UI" if sys.platform.startswith("win") else "DejaVu Sans"
MONO = "Consolas" if sys.platform.startswith("win") else "DejaVu Sans Mono"
P = dict(PALETTES["light"])          # current palette (mutated on switch)


# --------------------------------------------------------------------------- #
# Paths & settings
# --------------------------------------------------------------------------- #
def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    d = Path.home() / "Documents" / "Accio"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = app_dir()
    return d


def profiles_dir() -> Path:
    """Profiles live in Documents\\Accio\\profiles so they survive updates."""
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


# --------------------------------------------------------------------------- #
# Styling
# --------------------------------------------------------------------------- #
class ThemedText(tk.Text):
    """tk.Text that follows the active theme."""
    registry: list = []

    def __init__(self, master, mono=False, soft=False, **kw):
        kw.setdefault("font", (MONO, 10) if mono else (FONT, 10))
        kw.setdefault("highlightthickness", 1)
        kw.setdefault("padx", 10)
        kw.setdefault("pady", 8)
        super().__init__(master, relief="flat", borderwidth=0, **kw)
        self._soft = soft
        ThemedText.registry.append(self)
        self.retheme()

    def retheme(self):
        try:
            self.configure(background=P["mono_bg"] if self._soft else P["surface"], foreground=P["text"],
                           insertbackground=P["text"], selectbackground=P["select"],
                           selectforeground=P["select_fg"], highlightbackground=P["border"],
                           highlightcolor=P["accent"])
            self.tag_configure("affirmed", background=P["hl_aff_bg"], foreground=P["hl_aff_fg"],
                               font=(FONT, 10, "bold"))
            self.tag_configure("uncertain", background=P["hl_unc_bg"], foreground=P["hl_unc_fg"],
                               font=(FONT, 10, "bold"))
            self.tag_configure("negated", foreground=P["neg"], overstrike=True)
            self.tag_configure("h1", font=(FONT, 12, "bold"), foreground=P["accent"], spacing1=6, spacing3=4)
            self.tag_configure("muted", foreground=P["muted"])
        except tk.TclError:
            pass


class ThemedListbox(tk.Listbox):
    registry: list = []

    def __init__(self, master, **kw):
        super().__init__(master, relief="flat", borderwidth=0, highlightthickness=1, activestyle="none",
                         font=(FONT, 10), **kw)
        ThemedListbox.registry.append(self)
        self.retheme()

    def retheme(self):
        try:
            self.configure(background=P["surface"], foreground=P["text"], selectbackground=P["accent"],
                           selectforeground=P["accent_fg"], highlightbackground=P["border"])
        except tk.TclError:
            pass


def apply_style(root: tk.Tk, mode: str):
    P.clear()
    P.update(PALETTES[mode])
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure(".", background=P["bg"], foreground=P["text"], fieldbackground=P["surface"],
                 bordercolor=P["border"], lightcolor=P["border"], darkcolor=P["border"],
                 troughcolor=P["surface2"], selectbackground=P["select"], selectforeground=P["select_fg"],
                 insertcolor=P["text"], font=(FONT, 10), focuscolor=P["accent"])
    st.configure("TFrame", background=P["bg"])
    st.configure("Card.TFrame", background=P["surface"], relief="solid", borderwidth=1)
    st.configure("Flat.TFrame", background=P["surface"], borderwidth=0)
    st.configure("Card.TLabel", background=P["surface"], foreground=P["text"])
    st.configure("CardMuted.TLabel", background=P["surface"], foreground=P["muted"], font=(FONT, 9))
    st.configure("Section.TLabel", background=P["surface"], foreground=P["accent"], font=(FONT, 9, "bold"))
    st.configure("TLabel", background=P["bg"], foreground=P["text"])
    st.configure("Muted.TLabel", background=P["bg"], foreground=P["muted"], font=(FONT, 9))
    st.configure("Big.TLabel", background=P["bg"], foreground=P["text"], font=(FONT, 15, "bold"))
    st.configure("Result.TLabel", background=P["surface"], font=(FONT, 12, "bold"))
    st.configure("StatNum.TLabel", background=P["surface"], foreground=P["text"], font=(FONT, 20, "bold"))
    st.configure("StatCap.TLabel", background=P["surface"], foreground=P["muted"], font=(FONT, 9))
    for k in CLASSES:
        st.configure(f"{k}.StatNum.TLabel", background=P["surface"], foreground=P[k.lower() + "_fg"],
                     font=(FONT, 20, "bold"))

    st.configure("TButton", background=P["surface2"], foreground=P["text"], padding=(10, 5),
                 bordercolor=P["border"], focusthickness=0)
    st.map("TButton", background=[("active", P["select"]), ("disabled", P["surface2"])],
           foreground=[("active", P["text"]), ("disabled", P["muted"])])
    st.configure("Accent.TButton", background=P["accent"], foreground=P["accent_fg"],
                 font=(FONT, 11, "bold"), padding=(14, 9), bordercolor=P["accent"])
    st.map("Accent.TButton", background=[("active", P["accent_hover"]), ("disabled", P["border"])],
           foreground=[("active", P["accent_fg"]), ("disabled", P["muted"])])
    st.configure("Small.TButton", padding=(6, 3), font=(FONT, 9))
    st.configure("Header.TButton", background=P["header"], foreground=P["header_fg"],
                 bordercolor=P["header_muted"], padding=(10, 4), font=(FONT, 9))
    st.map("Header.TButton", background=[("active", P["badge"])], foreground=[("active", "#FFFFFF")])

    for w in ("TEntry", "TCombobox", "TSpinbox"):
        st.configure(w, fieldbackground=P["surface"], foreground=P["text"], bordercolor=P["border"],
                     arrowcolor=P["muted"], padding=4, background=P["surface2"])
    st.map("TCombobox", fieldbackground=[("readonly", P["surface"]), ("disabled", P["surface2"])],
           foreground=[("readonly", P["text"])], selectbackground=[("readonly", P["surface"])],
           selectforeground=[("readonly", P["text"])])
    root.option_add("*TCombobox*Listbox.background", P["surface"])
    root.option_add("*TCombobox*Listbox.foreground", P["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", P["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", P["accent_fg"])

    for w in ("TCheckbutton", "TRadiobutton"):
        st.configure(w, background=P["surface"], foreground=P["text"], indicatorbackground=P["surface"],
                     indicatorforeground=P["accent"])
        st.map(w, background=[("active", P["surface"])], indicatorbackground=[("selected", P["accent"])],
               indicatorforeground=[("selected", P["accent_fg"])])

    st.configure("TNotebook", background=P["bg"], borderwidth=0, tabmargins=(0, 4, 0, 0))
    st.configure("TNotebook.Tab", background=P["bg"], foreground=P["muted"], padding=(16, 8),
                 font=(FONT, 10, "bold"), borderwidth=0)
    st.map("TNotebook.Tab", background=[("selected", P["surface"])], foreground=[("selected", P["accent"])])

    st.configure("Treeview", background=P["surface"], fieldbackground=P["surface"], foreground=P["text"],
                 rowheight=28, bordercolor=P["border"], font=(FONT, 10))
    st.map("Treeview", background=[("selected", P["select"])], foreground=[("selected", P["select_fg"])])
    st.configure("Treeview.Heading", background=P["surface2"], foreground=P["muted"], relief="flat",
                 font=(FONT, 9, "bold"), padding=6)
    st.map("Treeview.Heading", background=[("active", P["select"])])
    st.configure("TProgressbar", background=P["accent"], troughcolor=P["surface2"], bordercolor=P["border"],
                 thickness=6)
    st.configure("Vertical.TScrollbar", background=P["surface2"], troughcolor=P["surface"],
                 arrowcolor=P["muted"], bordercolor=P["surface"])
    st.configure("TPanedwindow", background=P["surface"])
    st.configure("Status.TLabel", background=P["surface"], foreground=P["muted"], font=(FONT, 9),
                 padding=(12, 4))

    root.configure(background=P["bg"])
    for w in ThemedText.registry + ThemedListbox.registry:
        w.retheme()


def card(master, title=None, **pack):
    """Panel with an optional small-caps section heading."""
    outer = ttk.Frame(master, style="Card.TFrame", padding=12)
    if pack:
        outer.pack(**pack)
    if title:
        ttk.Label(outer, text=title.upper(), style="Section.TLabel").pack(anchor="w", pady=(0, 6))
    return outer


# --------------------------------------------------------------------------- #
# Highlighting helpers
# --------------------------------------------------------------------------- #
def hit_tag(h):
    if h.negated:
        return "negated"
    return "uncertain" if (h.uncertain or h.historical or h.section == "history") else "affirmed"


def show_highlighted(text_widget: tk.Text, result):
    text_widget.configure(state="normal")
    text_widget.delete("1.0", "end")
    text_widget.insert("1.0", result.text)
    for h in result.hits:
        text_widget.tag_add(hit_tag(h), f"1.0+{h.start}c", f"1.0+{h.end}c")
    text_widget.configure(state="disabled")


def show_explanation(w: tk.Text, result):
    w.configure(state="normal")
    w.delete("1.0", "end")
    w.insert("end", f"{result.classification}   ·   score {result.score:g}   ·   "
                    f"required combination {'met' if result.requirement_met else 'not met'}\n", "h1")
    if not result.hits:
        w.insert("end", "No keywords from this profile were found.", "muted")
    for h in result.hits:
        w.insert("end", f"{h.concept[:28]:<30}")
        w.insert("end", f"“{h.term}”", hit_tag(h))
        w.insert("end", f"   {h.status} · {h.section} · {h.contribution:+g} pts\n", "muted")
    w.configure(state="disabled")


def methods_text(prof: Profile) -> str:
    """A ready-to-adapt Methods paragraph describing the run."""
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
        f"mentions (e.g. “possible”, “cannot be excluded”) were weighted ×{F_UNCERTAIN:g}, mentions referring to "
        f"prior examinations ×{F_HISTORICAL:g}, and mentions within the clinical-history/indication section "
        f"×{F_HISTORY_SECTION:g}; mentions in the impression/conclusion section were weighted "
        f"×{prof.impression_bonus:g}. Each concept contributed once per report (its highest-weighted mention). "
        f"Reports scoring ≥ {prof.likely_threshold:g} were classified as Likely, ≥ {prof.possible_threshold:g} "
        f"as Possible, and otherwise as Unlikely.{req}"
    )


# --------------------------------------------------------------------------- #
# Profile editor
# --------------------------------------------------------------------------- #
class ProfileEditor(tk.Toplevel):
    def __init__(self, master, profile: Profile, path: Path | None, on_save):
        super().__init__(master, background=P["bg"])
        self.title(f"{APP_NAME} – Search profile editor")
        self.geometry("980x720")
        self.minsize(820, 580)
        self.transient(master)
        self.on_save, self.path = on_save, path
        self.concepts = [{"name": c.name, "weight": c.weight, "terms": list(c.terms)} for c in profile.concepts]
        self.current = None

        wrap = ttk.Frame(self, padding=14)
        wrap.pack(fill="both", expand=True)

        top = card(wrap, "Profile", fill="x")
        g = ttk.Frame(top, style="Flat.TFrame")
        g.pack(fill="x")
        self.name = tk.StringVar(value=profile.name)
        self.desc = tk.StringVar(value=profile.description)
        self.likely = tk.DoubleVar(value=profile.likely_threshold)
        self.possible = tk.DoubleVar(value=profile.possible_threshold)
        self.bonus = tk.DoubleVar(value=profile.impression_bonus)
        ttk.Label(g, text="Name", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(g, textvariable=self.name).grid(row=0, column=1, columnspan=5, sticky="we", padx=8, pady=3)
        ttk.Label(g, text="Description", style="Card.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Entry(g, textvariable=self.desc).grid(row=1, column=1, columnspan=5, sticky="we", padx=8, pady=3)
        for col, (lbl, var) in enumerate([("Likely if score ≥", self.likely), ("Possible if score ≥", self.possible),
                                          ("Impression weight ×", self.bonus)]):
            ttk.Label(g, text=lbl, style="Card.TLabel").grid(row=2, column=col * 2, sticky="w", pady=(8, 0))
            ttk.Spinbox(g, from_=-100, to=1000, increment=0.5, textvariable=var, width=7).grid(
                row=2, column=col * 2 + 1, sticky="w", padx=8, pady=(8, 0))
        g.columnconfigure(5, weight=1)

        bot = ttk.Frame(wrap)
        bot.pack(fill="x", side="bottom", pady=(10, 0))
        ttk.Button(bot, text="Save profile", style="Accent.TButton", command=self._save).pack(side="right")
        ttk.Button(bot, text="Cancel", command=self.destroy).pack(side="right", padx=8)

        req = card(wrap, "Required combinations (optional)", fill="x", side="bottom")
        ttk.Label(req, style="CardMuted.TLabel",
                  text="One combination per line, concepts joined with  +  .  “Likely” needs at least one line "
                       "confidently present.").pack(anchor="w")
        self.req = ThemedText(req, mono=True, soft=True, height=3)
        self.req.pack(fill="x", pady=(6, 0))
        self.req.insert("1.0", "\n".join(" + ".join(g) for g in profile.required_groups))

        body = ttk.Frame(wrap)
        body.pack(fill="both", expand=True, pady=10)
        left = card(body, "Concepts", side="left", fill="y")
        bf = ttk.Frame(left, style="Flat.TFrame")
        bf.pack(fill="x", side="bottom", pady=(8, 0))
        ttk.Button(bf, text="+ Add concept", style="Small.TButton", command=self._add).pack(side="left", expand=True, fill="x")
        ttk.Button(bf, text="Remove", style="Small.TButton", command=self._remove).pack(side="left", padx=(6, 0))
        self.lb = ThemedListbox(left, width=34, exportselection=False)
        self.lb.pack(fill="y", expand=True)
        self.lb.bind("<<ListboxSelect>>", self._select)

        right = card(body, "Selected concept", side="left", fill="both", expand=True, padx=(10, 0))
        rg = ttk.Frame(right, style="Flat.TFrame")
        rg.pack(fill="both", expand=True)
        self.cname = tk.StringVar()
        self.cweight = tk.DoubleVar(value=1)
        ttk.Label(rg, text="Concept name", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Entry(rg, textvariable=self.cname).grid(row=0, column=1, sticky="we", padx=8)
        ttk.Label(rg, text="Weight (points)", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        ttk.Spinbox(rg, from_=-50, to=50, increment=0.5, textvariable=self.cweight, width=7).grid(
            row=1, column=1, sticky="w", padx=8)
        ttk.Label(rg, style="CardMuted.TLabel", justify="left",
                  text="Keywords / synonyms, one per line.   *  = any ending (microbleed* → microbleeds)\n"
                       "SHORT CAPITALS (CAA, PRES) match capitals only.   Negative weight = evidence against."
                  ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 6))
        self.terms = ThemedText(rg, mono=True, soft=True, height=10, undo=True)
        self.terms.grid(row=3, column=0, columnspan=2, sticky="nsew")
        rg.columnconfigure(1, weight=1)
        rg.rowconfigure(3, weight=1)

        self._refresh_list()
        if self.concepts:
            self.lb.selection_set(0)
            self._select()
        self.grab_set()

    def _refresh_list(self):
        self.lb.delete(0, "end")
        for c in self.concepts:
            self.lb.insert("end", f"  {c['weight']:+5g}   {c['name']}")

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
            messagebox.showwarning(APP_NAME, "Please give the profile a name.", parent=self)
            return
        names = {c["name"] for c in self.concepts}
        groups = []
        for line in self.req.get("1.0", "end").splitlines():
            g = [x.strip() for x in line.split("+") if x.strip()]
            if g:
                bad = [x for x in g if x not in names]
                if bad:
                    messagebox.showwarning(APP_NAME, "Required combination uses unknown concept(s):\n"
                                           + ", ".join(bad), parent=self)
                    return
                groups.append(g)
        try:
            prof = Profile.from_dict({
                "name": name, "description": self.desc.get(),
                "likely_threshold": float(self.likely.get()), "possible_threshold": float(self.possible.get()),
                "impression_bonus": float(self.bonus.get()), "concepts": self.concepts, "required_groups": groups,
            })
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Profile is not valid:\n{e}", parent=self)
            return
        path = profiles_dir() / (safe_filename(name) + ".json")
        if self.path and self.path != path and self.path.exists():
            self.path.unlink()
        prof.save(path)
        self.on_save(path)
        self.destroy()


# --------------------------------------------------------------------------- #
# Main window
# --------------------------------------------------------------------------- #
class AccioApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.settings = load_settings()
        self.theme_mode = self.settings.get("theme", "light")
        apply_style(self, self.theme_mode)
        self.title(f"{APP_NAME} — Clinical text phenotyping")
        self.geometry("1280x820")
        self.minsize(1040, 680)

        self.results = []
        self.last_output = None
        self.profile_paths: dict[str, Path] = {}

        self._build_header()
        self.status = tk.StringVar(value="Ready.  All processing is local — no data leaves this computer.")
        ttk.Label(self, textvariable=self.status, style="Status.TLabel", anchor="w").pack(fill="x", side="bottom")

        main = ttk.Frame(self, padding=(14, 12))
        main.pack(fill="both", expand=True)
        side = ttk.Frame(main, width=360)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self._build_sidebar(side)

        self.nb = ttk.Notebook(main)
        self.nb.pack(side="left", fill="both", expand=True, padx=(14, 0))
        self._build_results_tab()
        self._build_try_tab()
        self._build_methods_tab()

        self.load_profiles(self._remembered_profile())

    # ------------------------------------------------------------ header
    def _build_header(self):
        self.header = tk.Frame(self, height=64)
        self.header.pack(fill="x")
        self.h_title = tk.Label(self.header, text="✦ Accio", font=(FONT, 20, "bold"))
        self.h_title.pack(side="left", padx=(18, 6), pady=10)
        self.h_badge = tk.Label(self.header, text=f" v{SHORT_VERSION} ", font=(FONT, 9, "bold"))
        self.h_badge.pack(side="left", pady=(6, 0))
        self.h_sub = tk.Label(self.header, text="Rule-based clinical text phenotyping  ·  radiology report screening",
                              font=(FONT, 10))
        self.h_sub.pack(side="left", padx=16, pady=(6, 0))
        self.theme_btn = ttk.Button(self.header, style="Header.TButton", command=self.toggle_theme)
        self.theme_btn.pack(side="right", padx=(6, 18))
        ttk.Button(self.header, text="About", style="Header.TButton", command=self.about).pack(side="right")
        self._theme_header()

    def _theme_header(self):
        self.header.configure(background=P["header"])
        self.h_title.configure(background=P["header"], foreground=P["header_fg"])
        self.h_badge.configure(background=P["badge"], foreground="#FFFFFF")
        self.h_sub.configure(background=P["header"], foreground=P["header_muted"])
        self.theme_btn.configure(text="☀  Light mode" if self.theme_mode == "dark" else "☾  Dark mode")

    def toggle_theme(self):
        self.theme_mode = "dark" if self.theme_mode == "light" else "light"
        apply_style(self, self.theme_mode)
        self._theme_header()
        self._theme_tree()
        for w in self.winfo_children():
            if isinstance(w, tk.Toplevel):
                w.configure(background=P["bg"])
        save_settings(theme=self.theme_mode)

    def about(self):
        messagebox.showinfo(APP_NAME, f"{APP_NAME}\nRule-based clinical text phenotyping.\n\n"
                                      "Searches free-text reports for weighted, context-aware concepts "
                                      "(negation, uncertainty, report section) and exports auditable results "
                                      "to Excel.\n\nAll processing happens locally on this computer.")

    # ------------------------------------------------------------ sidebar
    def _build_sidebar(self, side):
        c1 = card(side, "①  Search profile", fill="x")
        self.profile_var = tk.StringVar()
        self.profile_cb = ttk.Combobox(c1, textvariable=self.profile_var, state="readonly")
        self.profile_cb.pack(fill="x")
        self.profile_cb.bind("<<ComboboxSelected>>", lambda e: self._profile_changed())
        self.profile_desc = ttk.Label(c1, text="", style="CardMuted.TLabel", wraplength=320, justify="left")
        self.profile_desc.pack(fill="x", pady=6)
        bf = ttk.Frame(c1, style="Flat.TFrame")
        bf.pack(fill="x")
        for i, (txt, cmd) in enumerate([("Edit", self.edit_profile), ("New", self.new_profile),
                                         ("Duplicate", self.dup_profile), ("Delete", self.del_profile)]):
            ttk.Button(bf, text=txt, style="Small.TButton", command=cmd).grid(row=0, column=i, sticky="we", padx=1)
            bf.columnconfigure(i, weight=1)
        ttk.Button(c1, text="Open profiles folder", style="Small.TButton",
                   command=lambda: open_path(profiles_dir())).pack(fill="x", pady=(4, 0))

        c2 = card(side, "②  Data source", fill="x", pady=10)
        self.mode = tk.StringVar(value=self.settings.get("mode", "folder"))
        ttk.Radiobutton(c2, text="Folder of reports  (.txt .docx .pdf .rtf)", variable=self.mode, value="folder",
                        command=self._mode_changed).pack(anchor="w")
        ttk.Radiobutton(c2, text="Spreadsheet, one report per row  (.xlsx .csv)", variable=self.mode,
                        value="table", command=self._mode_changed).pack(anchor="w", pady=(2, 6))
        row = ttk.Frame(c2, style="Flat.TFrame")
        row.pack(fill="x")
        self.in_path = tk.StringVar()
        ttk.Entry(row, textvariable=self.in_path).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse", style="Small.TButton", command=self.browse_input).pack(side="left", padx=(4, 0))
        self.tbl = ttk.Frame(c2, style="Flat.TFrame")
        self.sheet_var, self.text_col, self.id_col = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for r, (lbl, var, attr) in enumerate([("Sheet", self.sheet_var, "sheet_cb"),
                                              ("Text column", self.text_col, "text_cb"),
                                              ("ID column", self.id_col, "id_cb")]):
            ttk.Label(self.tbl, text=lbl, style="Card.TLabel").grid(row=r, column=0, sticky="w", pady=2)
            cb = ttk.Combobox(self.tbl, textvariable=var, state="readonly")
            cb.grid(row=r, column=1, sticky="we", padx=(8, 0), pady=2)
            setattr(self, attr, cb)
        self.tbl.columnconfigure(1, weight=1)
        self.sheet_cb.bind("<<ComboboxSelected>>", lambda e: self._load_columns())

        c3 = card(side, "③  Output", fill="x")
        row = ttk.Frame(c3, style="Flat.TFrame")
        row.pack(fill="x")
        self.out_path = tk.StringVar()
        ttk.Entry(row, textvariable=self.out_path).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Save as", style="Small.TButton", command=self.browse_output).pack(side="left", padx=(4, 0))
        self.include_text = tk.BooleanVar(value=True)
        ttk.Checkbutton(c3, text="Include highlighted report text", variable=self.include_text).pack(anchor="w", pady=(6, 0))

        self.run_btn = ttk.Button(side, text="✦  Accio!   Run analysis", style="Accent.TButton", command=self.run_batch)
        self.run_btn.pack(fill="x", pady=(12, 6))
        self.progress = ttk.Progressbar(side, mode="determinate")
        self.progress.pack(fill="x")
        self.open_btn = ttk.Button(side, text="Open Excel results", command=lambda: open_path(self.last_output),
                                   state="disabled")
        self.open_btn.pack(fill="x", pady=(8, 0))
        self._mode_changed()

    # ------------------------------------------------------------ results tab
    def _build_results_tab(self):
        f = ttk.Frame(self.nb, padding=12, style="Flat.TFrame")
        self.nb.add(f, text="Results")

        stats = ttk.Frame(f, style="Flat.TFrame")
        stats.pack(fill="x")
        self.stat = {}
        for i, (key, cap) in enumerate([("N", "Reports analysed"), ("Likely", "Likely"),
                                        ("Possible", "Possible"), ("Unlikely", "Unlikely")]):
            box = ttk.Frame(stats, style="Card.TFrame", padding=(14, 8))
            box.grid(row=0, column=i, sticky="we", padx=(0 if i == 0 else 8, 0))
            stats.columnconfigure(i, weight=1)
            num = ttk.Label(box, text="—", style=("StatNum.TLabel" if key == "N" else f"{key}.StatNum.TLabel"))
            num.pack(anchor="w")
            sub = ttk.Label(box, text=cap, style="StatCap.TLabel")
            sub.pack(anchor="w")
            self.stat[key] = (num, sub, cap)

        bar = ttk.Frame(f, style="Flat.TFrame")
        bar.pack(fill="x", pady=(12, 6))
        ttk.Label(bar, text="Show", style="Card.TLabel").pack(side="left")
        self.show = {k: tk.BooleanVar(value=True) for k in CLASSES}
        for k, v in self.show.items():
            ttk.Checkbutton(bar, text=k, variable=v, command=self._fill_tree).pack(side="left", padx=6)
        self.filter = tk.StringVar()
        self.filter.trace_add("write", lambda *_: self._fill_tree())
        ttk.Entry(bar, textvariable=self.filter, width=28).pack(side="right")
        ttk.Label(bar, text="Filter by ID / concept", style="CardMuted.TLabel").pack(side="right", padx=6)

        ttk.Label(f, text="Double-click a row to inspect the report with highlighted evidence.  "
                          "Click a column heading to sort.", style="CardMuted.TLabel").pack(anchor="w", side="bottom",
                                                                                             pady=(6, 0))
        tw = ttk.Frame(f, style="Flat.TFrame")
        tw.pack(fill="both", expand=True)
        cols = ("id", "class", "score", "concepts", "source")
        self.tree = ttk.Treeview(tw, columns=cols, show="headings")
        for c, t, w in zip(cols, ("Report ID", "Classification", "Score", "Concepts found", "Source"),
                           (130, 110, 70, 440, 200)):
            self.tree.heading(c, text=t, command=lambda c=c: self._sort(c))
            self.tree.column(c, width=w, anchor="w" if c in ("id", "concepts", "source") else "center")
        sb = ttk.Scrollbar(tw, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        self.tree.bind("<Double-1>", self._open_report)
        self._theme_tree()

    def _theme_tree(self):
        for k in CLASSES:
            self.tree.tag_configure(k, background=P[k.lower()], foreground=P["text"])

    # ------------------------------------------------------------ try tab
    def _build_try_tab(self):
        f = ttk.Frame(self.nb, padding=12, style="Flat.TFrame")
        self.nb.add(f, text="Single-report analysis")
        top = ttk.Frame(f, style="Flat.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Paste one report to test and tune the active profile.", style="Card.TLabel").pack(side="left")
        ttk.Button(top, text="Analyze  (Ctrl+Enter)", style="Accent.TButton", command=self.analyze_one).pack(side="right")
        ttk.Button(top, text="Clear", command=lambda: self.try_in.delete("1.0", "end")).pack(side="right", padx=6)
        self.try_class = ttk.Label(top, text="", style="Result.TLabel")
        self.try_class.pack(side="right", padx=14)

        legend = ttk.Frame(f, style="Flat.TFrame")
        legend.pack(fill="x", pady=(8, 4))
        ttk.Label(legend, text="Legend:", style="CardMuted.TLabel").pack(side="left", padx=(0, 6))
        for tag, txt in (("affirmed", "counted"), ("uncertain", "uncertain / history"), ("negated", "negated")):
            t = ThemedText(legend, height=1, width=len(txt) + 2, highlightthickness=0, padx=2, pady=2)
            t.insert("1.0", f" {txt} ", tag)
            t.configure(state="disabled")
            t.pack(side="left", padx=(0, 6))

        pw = ttk.PanedWindow(f, orient="vertical")
        pw.pack(fill="both", expand=True, pady=4)
        self.try_in = ThemedText(pw, height=8, wrap="word", undo=True)
        pw.add(self.try_in, weight=1)
        self.try_view = ThemedText(pw, height=8, wrap="word", state="disabled", soft=True)
        pw.add(self.try_view, weight=2)
        self.try_expl = ThemedText(pw, mono=True, soft=True, height=7, wrap="word", state="disabled")
        pw.add(self.try_expl, weight=1)
        self.try_in.bind("<Control-Return>", lambda e: (self.analyze_one(), "break")[1])

    # ------------------------------------------------------------ methods tab
    def _build_methods_tab(self):
        f = ttk.Frame(self.nb, padding=12, style="Flat.TFrame")
        self.nb.add(f, text="Methods")
        top = ttk.Frame(f, style="Flat.TFrame")
        top.pack(fill="x")
        ttk.Label(top, text="Auto-generated description of the active profile — adapt it for your manuscript.",
                  style="Card.TLabel").pack(side="left")
        ttk.Button(top, text="Copy to clipboard", command=self._copy_methods).pack(side="right")
        self.methods = ThemedText(f, wrap="word", soft=True, font=(FONT, 11), spacing2=4, padx=16, pady=12)
        self.methods.pack(fill="both", expand=True, pady=(10, 0))

    def _update_methods(self, prof):
        self.methods.configure(state="normal")
        self.methods.delete("1.0", "end")
        if prof:
            self.methods.insert("end", "Methods — text classification\n", "h1")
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
            self.status.set("Methods paragraph copied to clipboard.")

    # ------------------------------------------------------------ profiles
    def _remembered_profile(self):
        p = self.settings.get("profile")
        return Path(p) if p else None

    def load_profiles(self, select: Path | None = None):
        self.profile_paths = {}
        for p in sorted(profiles_dir().glob("*.json")):
            try:
                self.profile_paths[Profile.load(p).name] = p
            except Exception:
                self.profile_paths[f"⚠ {p.name} (invalid)"] = p
        names = list(self.profile_paths)
        self.profile_cb["values"] = names
        chosen = next((n for n, p in self.profile_paths.items() if select and p == select), None)
        if chosen:
            self.profile_var.set(chosen)
        elif self.profile_var.get() not in names:
            self.profile_var.set(names[0] if names else "")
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
        prof = self.current_profile() if self.profile_var.get() else None
        if prof:
            self.profile_desc.configure(text=f"{prof.description[:200]}\n\n{len(prof.concepts)} concepts  ·  "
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

    # ------------------------------------------------------------ input/output
    def _mode_changed(self):
        if self.mode.get() == "table":
            self.tbl.pack(fill="x", pady=(8, 0))
        else:
            self.tbl.pack_forget()
        save_settings(mode=self.mode.get())

    def browse_input(self):
        if self.mode.get() == "folder":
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
            try:
                sheets = sheet_names(p)
            except Exception as e:
                messagebox.showerror(APP_NAME, f"Could not open spreadsheet:\n{e}")
                return
            self.sheet_cb["values"] = sheets
            self.sheet_var.set(sheets[0] if sheets else "")
            self.sheet_cb.configure(state="readonly" if sheets else "disabled")
            self._load_columns()
        if not self.out_path.get():
            base = Path(p).parent if Path(p).is_file() else Path(p)
            self.out_path.set(str(base / f"Accio results {datetime.now():%Y-%m-%d %H%M}.xlsx"))

    def _load_columns(self):
        try:
            cols = table_columns(self.in_path.get(), self.sheet_var.get() or None)
        except Exception as e:
            messagebox.showerror(APP_NAME, f"Could not read columns:\n{e}")
            return
        self.text_cb["values"] = cols
        self.id_cb["values"] = ["(row number)"] + cols
        self.text_col.set(next((c for c in cols if any(k in c.lower() for k in ("report", "text", "finding", "impression"))),
                               cols[-1] if cols else ""))
        self.id_col.set(next((c for c in cols if any(k in c.lower() for k in ("id", "mrn", "accession", "patient"))),
                             "(row number)"))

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
            return messagebox.showwarning(APP_NAME, "Choose or create a search profile first.")
        if not src or not Path(src).exists():
            return messagebox.showwarning(APP_NAME, "Choose the reports folder or spreadsheet first.")
        if not out:
            return messagebox.showwarning(APP_NAME, "Choose where to save the Excel file.")
        if self.mode.get() == "table" and not self.text_col.get():
            return messagebox.showwarning(APP_NAME, "Choose which column contains the report text.")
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
            t0 = datetime.now()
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
            secs = (datetime.now() - t0).total_seconds()
            self.after(0, self._done, results, out, secs)
        except Exception as e:
            traceback.print_exc()
            self.after(0, self._failed, e)

    def _progress(self, i, n):
        self.progress.configure(maximum=n, value=i)
        self.status.set(f"Analysed {i:,} of {n:,} reports…")

    def _done(self, results, out, secs):
        self.results, self.last_output = results, out
        self.run_btn.configure(state="normal")
        self.open_btn.configure(state="normal")
        n = len(results)
        self.stat["N"][0].configure(text=f"{n:,}")
        for k in CLASSES:
            c = sum(r.classification == k for r in results)
            num, sub, cap = self.stat[k]
            num.configure(text=f"{c:,}")
            sub.configure(text=f"{cap}  ·  {100 * c / max(n, 1):.1f} %")
        self.status.set(f"Done — {n:,} reports in {secs:.1f} s.  Saved to {out}")
        self.nb.select(0)
        self._fill_tree()

    def _failed(self, e):
        self.run_btn.configure(state="normal")
        self.status.set("Failed.")
        messagebox.showerror(APP_NAME, str(e))

    def _fill_tree(self):
        self.tree.delete(*self.tree.get_children())
        q = self.filter.get().strip().lower()
        for i, r in enumerate(self.results):
            if not self.show[r.classification].get():
                continue
            concepts = ", ".join(f"{k} ({v:+g})" for k, v in r.found.items())
            if q and q not in r.report_id.lower() and q not in concepts.lower():
                continue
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
        win = tk.Toplevel(self, background=P["bg"])
        win.title(f"{APP_NAME} – {r.report_id}")
        win.geometry("900x700")
        wrap = ttk.Frame(win, padding=14)
        wrap.pack(fill="both", expand=True)
        ttk.Label(wrap, text=r.report_id, style="Big.TLabel").pack(anchor="w")
        ttk.Label(wrap, text=f"{r.classification}  ·  score {r.score:g}  ·  {r.source}",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        pw = ttk.PanedWindow(wrap, orient="vertical")
        pw.pack(fill="both", expand=True)
        t = ThemedText(pw, wrap="word")
        pw.add(t, weight=3)
        show_highlighted(t, r)
        e = ThemedText(pw, mono=True, soft=True, height=9, wrap="word")
        pw.add(e, weight=1)
        show_explanation(e, r)

    def analyze_one(self):
        prof = self.current_profile()
        if not prof:
            return messagebox.showwarning(APP_NAME, "Choose or create a search profile first.")
        r = analyze(self.try_in.get("1.0", "end-1c"), prof, "pasted")
        show_highlighted(self.try_view, r)
        self.try_class.configure(text=f"● {r.classification}",
                                 foreground=P[r.classification.lower() + "_fg"])
        show_explanation(self.try_expl, r)


def main():
    if sys.platform.startswith("win"):
        try:  # crisp text on high-DPI Windows 11 screens
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Accio.ClinicalText.1")
        except Exception:
            pass
    AccioApp().mainloop()


if __name__ == "__main__":
    main()
