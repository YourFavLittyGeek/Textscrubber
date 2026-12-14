"""Accio desktop app — modern interface built with CustomTkinter."""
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

import customtkinter as ctk

from . import __version__
from .engine import F_HISTORICAL, F_HISTORY_SECTION, F_UNCERTAIN, Profile, analyze, analyze_many
from .export import export
from .ingest import guess_mapping, read_folder, read_table, sheet_names, table_preview

SHORT_VERSION = ".".join(__version__.split(".")[:2])
APP_NAME = f"Accio v{SHORT_VERSION}"
CLASSES = ("Likely", "Possible", "Unlikely")
ROLES = [("MRN", "MRN", True), ("Report text", "Report text", True),
         ("Accession", "Accession number", False), ("Report date", "Report date", False)]
NONE = "— not used —"

# --------------------------------------------------------------------------- #
# Design tokens: (light, dark)
# --------------------------------------------------------------------------- #
BG = ("#F3F5F9", "#0D1117")
CARD = ("#FFFFFF", "#161B22")
CARD2 = ("#F7F8FB", "#1C2230")
BORDER = ("#E4E7EE", "#262D3A")
TEXT = ("#111827", "#E6EAF0")
MUTED = ("#6B7280", "#8B95A5")
ACCENT = ("#4F46E5", "#6366F1")
ACCENT_H = ("#4338CA", "#818CF8")
NAV_ACTIVE = ("#EEF0FF", "#1E2440")
SELECT = ("#E0E7FF", "#2A3366")
CLS_BG = {"Likely": ("#DCFCE7", "#12301F"), "Possible": ("#FEF3C7", "#33290D"), "Unlikely": CARD}
CLS_FG = {"Likely": ("#15803D", "#4ADE80"), "Possible": ("#B45309", "#FBBF24"), "Unlikely": MUTED}
HL_AFF = (("#FEE2E2", "#4C1D1D"), ("#991B1B", "#FCA5A5"))
HL_UNC = (("#FEF3C7", "#3D3210"), ("#92400E", "#FCD34D"))
HL_NEG = ("#9CA3AF", "#5B6472")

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


def data_dir() -> Path:
    d = Path.home() / "Documents" / "Accio"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError:
        d = app_dir()
    return d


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
    st.configure("Accio.Treeview.Heading", background=col(CARD2), foreground=col(MUTED), relief="flat",
                 borderwidth=0, font=(FONT, 9, "bold"), padding=(8, 8))
    st.map("Accio.Treeview.Heading", background=[("active", col(NAV_ACTIVE))])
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
    return ctk.CTkFrame(master, fg_color=CARD, corner_radius=14, border_width=1, border_color=BORDER, **kw)


def step_title(master, num, title, sub=None):
    row = ctk.CTkFrame(master, fg_color="transparent")
    row.pack(fill="x", padx=18, pady=(16, 2))
    ctk.CTkLabel(row, text=str(num), width=26, height=26, corner_radius=13, fg_color=NAV_ACTIVE,
                 text_color=ACCENT, font=F(12, "bold")).pack(side="left")
    ctk.CTkLabel(row, text=title, font=F(15, "bold"), text_color=TEXT).pack(side="left", padx=10)
    if sub:
        ctk.CTkLabel(master, text=sub, font=F(12), text_color=MUTED, anchor="w", justify="left").pack(
            fill="x", padx=18)
    return row


def ghost_button(master, text, command, width=0, **kw):
    return ctk.CTkButton(master, text=text, command=command, width=width or 10, height=32, corner_radius=8,
                         fg_color="transparent", hover_color=NAV_ACTIVE, border_width=1, border_color=BORDER,
                         text_color=TEXT, font=F(12), **kw)


def accent_button(master, text, command, height=40, **kw):
    return ctk.CTkButton(master, text=text, command=command, height=height, corner_radius=10, fg_color=ACCENT,
                         hover_color=ACCENT_H, text_color="#FFFFFF", font=F(14, "bold"), **kw)


def option_menu(master, values, variable=None, command=None, width=200):
    return ctk.CTkOptionMenu(master, values=values or [""], variable=variable, command=command, width=width,
                             height=34, corner_radius=8, fg_color=CARD2, button_color=CARD2,
                             button_hover_color=NAV_ACTIVE, text_color=TEXT, dropdown_fg_color=CARD,
                             dropdown_text_color=TEXT, dropdown_hover_color=NAV_ACTIVE, font=F(12),
                             dropdown_font=F(12), dynamic_resizing=False)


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
        w.insert("end", f"   {h.status} · {h.section} · {h.contribution:+g} pts\n", "muted")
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
        f"mentions (e.g. “possible”, “cannot be excluded”) were weighted ×{F_UNCERTAIN:g}, mentions referring to "
        f"prior examinations ×{F_HISTORICAL:g}, and mentions within the clinical-history/indication section "
        f"×{F_HISTORY_SECTION:g}; mentions in the impression/conclusion section were weighted "
        f"×{prof.impression_bonus:g}. Each concept contributed once per report (its highest-weighted mention). "
        f"Reports scoring ≥ {prof.likely_threshold:g} were classified as Likely, ≥ {prof.possible_threshold:g} "
        f"as Possible, and otherwise as Unlikely.{req}"
    )


def modal(win: ctk.CTkToplevel, master):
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
        ctk.CTkLabel(head, text="Map your columns", font=F(22, "bold"), text_color=TEXT).pack(anchor="w")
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

        ctk.CTkLabel(self, text="Search profile", font=F(22, "bold"), text_color=TEXT).pack(anchor="w", padx=24,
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
            ctk.CTkEntry(g, textvariable=var, height=34, corner_radius=8, border_color=BORDER, fg_color=CARD2,
                         text_color=TEXT, font=F(12)).grid(row=r, column=1, columnspan=6, sticky="we", padx=10, pady=4)
        for i, (lbl, var) in enumerate([("Likely if score ≥", self.likely), ("Possible if score ≥", self.possible),
                                        ("Impression weight ×", self.bonus)]):
            ctk.CTkLabel(g, text=lbl, font=F(12), text_color=MUTED).grid(row=2, column=i * 2, sticky="w", pady=(8, 0))
            ctk.CTkEntry(g, textvariable=var, width=70, height=34, corner_radius=8, border_color=BORDER,
                         fg_color=CARD2, text_color=TEXT, font=F(12)).grid(row=2, column=i * 2 + 1, sticky="w",
                                                                           padx=10, pady=(8, 0))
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
        ctk.CTkEntry(rg, textvariable=self.cname, height=34, corner_radius=8, border_color=BORDER, fg_color=CARD2,
                     text_color=TEXT, font=F(12)).grid(row=0, column=1, sticky="we", padx=10)
        ctk.CTkLabel(rg, text="Weight (points)", font=F(12), text_color=MUTED).grid(row=1, column=0, sticky="w", pady=8)
        ctk.CTkEntry(rg, textvariable=self.cweight, width=70, height=34, corner_radius=8, border_color=BORDER,
                     fg_color=CARD2, text_color=TEXT, font=F(12)).grid(row=1, column=1, sticky="w", padx=10)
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
    def __init__(self):
        self.settings = load_settings()
        ctk.set_appearance_mode(self.settings.get("theme", "light"))
        super().__init__(fg_color=BG)
        self.title(APP_NAME)
        self.geometry("1360x860")
        self.minsize(1120, 720)

        self.results = []
        self.last_output = None
        self.profile_paths: dict[str, Path] = {}
        self.mapping: dict = self.settings.get("mapping", {})
        self.sheet = None
        self.cls_filter = "All"

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self.pages = {}
        for name, builder in (("Analyze", self._page_analyze), ("Single report", self._page_single),
                              ("Methods", self._page_methods)):
            f = ctk.CTkFrame(self, fg_color="transparent")
            f.grid(row=0, column=1, sticky="nsew", padx=28, pady=22)
            builder(f)
            self.pages[name] = f
        style_ttk(self)
        self.show_page("Analyze")
        self.load_profiles(Path(self.settings["profile"]) if self.settings.get("profile") else None)
        self._update_source_label()

    # ------------------------------------------------------------ sidebar
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, width=230, corner_radius=0, fg_color=CARD, border_width=0)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        sb.pack_propagate(False)
        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=22, pady=(26, 30))
        ctk.CTkLabel(logo, text="✦", font=F(26, "bold"), text_color=ACCENT).pack(side="left")
        ctk.CTkLabel(logo, text=" Accio", font=F(26, "bold"), text_color=TEXT).pack(side="left")
        ctk.CTkLabel(logo, text=f" v{SHORT_VERSION} ", font=F(10, "bold"), fg_color=NAV_ACTIVE, text_color=ACCENT,
                     corner_radius=6).pack(side="left", padx=8, pady=(8, 0))

        self.nav = {}
        for name, icon in (("Analyze", "▦"), ("Single report", "▤"), ("Methods", "¶")):
            b = ctk.CTkButton(sb, text=f"  {icon}    {name}", anchor="w", height=42, corner_radius=10,
                              fg_color="transparent", hover_color=NAV_ACTIVE, text_color=TEXT, font=F(14),
                              command=lambda n=name: self.show_page(n))
            b.pack(fill="x", padx=14, pady=3)
            self.nav[name] = b

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=18, pady=22)
        ctk.CTkLabel(bottom, text="APPEARANCE", font=F(10, "bold"), text_color=MUTED).pack(anchor="w")
        self.theme_seg = ctk.CTkSegmentedButton(bottom, values=["☀ Light", "☾ Dark"], command=self.set_theme,
                                                font=F(12), height=32, corner_radius=8, selected_color=ACCENT,
                                                selected_hover_color=ACCENT_H, unselected_color=CARD2,
                                                unselected_hover_color=NAV_ACTIVE, fg_color=CARD2,
                                                text_color=(TEXT[0], TEXT[1]))
        self.theme_seg.set("☾ Dark" if ctk.get_appearance_mode() == "Dark" else "☀ Light")
        self.theme_seg.pack(fill="x", pady=(6, 16))
        ctk.CTkLabel(bottom, text="🔒  Runs 100 % offline.\nNo report leaves this computer.", font=F(11),
                     text_color=MUTED, justify="left").pack(anchor="w")

    def show_page(self, name):
        for n, f in self.pages.items():
            if n == name:
                f.tkraise()
        for n, b in self.nav.items():
            b.configure(fg_color=NAV_ACTIVE if n == name else "transparent",
                        text_color=ACCENT if n == name else TEXT, font=F(14, "bold" if n == name else "normal"))

    def set_theme(self, value):
        mode = "dark" if "Dark" in value else "light"
        self.theme_seg.set("☾ Dark" if mode == "dark" else "☀ Light")
        ctk.set_appearance_mode(mode)
        save_settings(theme=mode)
        self.after(50, lambda: style_ttk(self))

    # ------------------------------------------------------------ analyze page
    def _page_analyze(self, page):
        ctk.CTkLabel(page, text="Analyze reports", font=F(26, "bold"), text_color=TEXT).pack(anchor="w")
        ctk.CTkLabel(page, text="Choose what to look for, load your reports, and run.", font=F(13),
                     text_color=MUTED).pack(anchor="w", pady=(0, 16))

        steps = ctk.CTkFrame(page, fg_color="transparent")
        steps.pack(fill="x")
        for i in range(3):
            steps.grid_columnconfigure(i, weight=1, uniform="s")

        # 1 profile
        c1 = card(steps)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        step_title(c1, 1, "Search profile")
        self.profile_var = tk.StringVar()
        self.profile_menu = option_menu(c1, [], self.profile_var, lambda _: self._profile_changed(), width=300)
        self.profile_menu.pack(fill="x", padx=18, pady=(10, 6))
        self.profile_desc = ctk.CTkLabel(c1, text="", font=F(11), text_color=MUTED, justify="left", anchor="w",
                                         wraplength=320)
        self.profile_desc.pack(fill="x", padx=18)
        bf = ctk.CTkFrame(c1, fg_color="transparent")
        bf.pack(fill="x", padx=18, pady=(10, 16), side="bottom")
        for i, (t, cmd) in enumerate((("Edit", self.edit_profile), ("New", self.new_profile),
                                      ("Copy", self.dup_profile), ("Delete", self.del_profile))):
            ghost_button(bf, t, cmd).grid(row=0, column=i, sticky="we", padx=2)
            bf.grid_columnconfigure(i, weight=1)

        # 2 reports
        c2 = card(steps)
        c2.grid(row=0, column=1, sticky="nsew", padx=8)
        step_title(c2, 2, "Reports")
        self.mode = tk.StringVar(value=self.settings.get("mode_v2", "Excel / CSV"))
        ctk.CTkSegmentedButton(c2, values=["Excel / CSV", "Folder of files"], variable=self.mode,
                               command=lambda _: self._mode_changed(), font=F(12), height=32,
                               selected_color=ACCENT, selected_hover_color=ACCENT_H, unselected_color=CARD2,
                               unselected_hover_color=NAV_ACTIVE, fg_color=CARD2, text_color=(TEXT[0], TEXT[1])
                               ).pack(fill="x", padx=18, pady=(10, 8))
        self.in_path = tk.StringVar(value=self.settings.get("last_input", ""))
        row = ctk.CTkFrame(c2, fg_color="transparent")
        row.pack(fill="x", padx=18)
        self.in_label = ctk.CTkLabel(row, text="", font=F(12), text_color=TEXT, anchor="w", fg_color=CARD2,
                                     corner_radius=8, height=34)
        self.in_label.pack(side="left", fill="x", expand=True)
        ghost_button(row, "Browse", self.browse_input, width=80).pack(side="left", padx=(6, 0))
        self.map_label = ctk.CTkLabel(c2, text="", font=ctk.CTkFont(family=MONO, size=11), text_color=MUTED, justify="left", anchor="w")
        self.map_label.pack(fill="x", padx=18, pady=(8, 0))
        self.map_btn = ghost_button(c2, "⇄  Map columns…", self.open_mapper)
        self.map_btn.pack(fill="x", padx=18, pady=(8, 16), side="bottom")

        # 3 run
        c3 = card(steps)
        c3.grid(row=0, column=2, sticky="nsew", padx=(8, 0))
        step_title(c3, 3, "Run")
        self.out_path = tk.StringVar()
        row = ctk.CTkFrame(c3, fg_color="transparent")
        row.pack(fill="x", padx=18, pady=(10, 0))
        self.out_label = ctk.CTkLabel(row, text="Excel file: choose a location", font=F(12), text_color=TEXT,
                                      anchor="w", fg_color=CARD2, corner_radius=8, height=34)
        self.out_label.pack(side="left", fill="x", expand=True)
        ghost_button(row, "Save as", self.browse_output, width=80).pack(side="left", padx=(6, 0))
        self.include_text = tk.BooleanVar(value=True)
        ctk.CTkSwitch(c3, text="Include highlighted report text", variable=self.include_text, font=F(12),
                      text_color=TEXT, progress_color=ACCENT).pack(anchor="w", padx=18, pady=10)
        self.run_btn = accent_button(c3, "✦   Accio!   Run analysis", self.run_batch, height=44)
        self.run_btn.pack(fill="x", padx=18)
        self.progress = ctk.CTkProgressBar(c3, height=6, progress_color=ACCENT, fg_color=CARD2)
        self.progress.set(0)
        self.progress.pack(fill="x", padx=18, pady=(10, 16))

        # stats
        stats = ctk.CTkFrame(page, fg_color="transparent")
        stats.pack(fill="x", pady=16)
        self.stat = {}
        for i, (key, cap) in enumerate((("N", "Reports analysed"), ("Likely", "Likely"),
                                        ("Possible", "Possible"), ("Unlikely", "Unlikely"))):
            stats.grid_columnconfigure(i, weight=1, uniform="t")
            b = card(stats)
            b.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            if key != "N":
                ctk.CTkFrame(b, width=4, height=40, fg_color=CLS_FG[key], corner_radius=2).pack(
                    side="left", padx=(14, 0), pady=14)
            inner = ctk.CTkFrame(b, fg_color="transparent")
            inner.pack(side="left", padx=14, pady=10)
            num = ctk.CTkLabel(inner, text="—", font=F(26, "bold"), text_color=TEXT if key == "N" else CLS_FG[key])
            num.pack(anchor="w")
            sub = ctk.CTkLabel(inner, text=cap, font=F(12), text_color=MUTED)
            sub.pack(anchor="w")
            self.stat[key] = (num, sub, cap)

        # results
        res = card(page)
        res.pack(fill="both", expand=True)
        bar = ctk.CTkFrame(res, fg_color="transparent")
        bar.pack(fill="x", padx=18, pady=(14, 10))
        ctk.CTkLabel(bar, text="Results", font=F(15, "bold"), text_color=TEXT).pack(side="left")
        self.filter_seg = ctk.CTkSegmentedButton(bar, values=["All", *CLASSES], command=self._set_filter, font=F(12),
                                                 height=30, selected_color=ACCENT, selected_hover_color=ACCENT_H,
                                                 unselected_color=CARD2, unselected_hover_color=NAV_ACTIVE,
                                                 fg_color=CARD2, text_color=(TEXT[0], TEXT[1]))
        self.filter_seg.set("All")
        self.filter_seg.pack(side="left", padx=18)
        self.open_btn = ghost_button(bar, "Open Excel", lambda: open_path(self.last_output), width=110,
                                     state="disabled")
        self.open_btn.pack(side="right")
        self.search = ctk.CTkEntry(bar, placeholder_text="Search MRN, accession or concept…", width=280,
                                   height=32, corner_radius=8, border_color=BORDER, fg_color=CARD2, text_color=TEXT,
                                   font=F(12))
        self.search.pack(side="right", padx=10)
        self.search.bind("<KeyRelease>", lambda e: self._fill_tree())
        cols = ("MRN", "Accession", "Report date", "Classification", "Score", "Concepts found")
        frame, self.tree = make_tree(res, cols, (130, 140, 140, 150, 80, 520))
        frame.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        for c in cols:
            self.tree.heading(c, text=c.upper(), command=lambda c=c: self._sort(c))
        self.tree.bind("<Double-1>", self._open_report)
        self.status = ctk.CTkLabel(res, text="Double-click a row to read the report with highlighted evidence.",
                                   font=F(11), text_color=MUTED, anchor="w")
        self.status.pack(fill="x", padx=18, pady=(0, 10))
        self._mode_changed(save=False)

    # ------------------------------------------------------------ single report page
    def _page_single(self, page):
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text="Single report", font=F(26, "bold"), text_color=TEXT).pack(side="left")
        accent_button(top, "Analyze   Ctrl+Enter", self.analyze_one, width=190).pack(side="right")
        ghost_button(top, "Clear", lambda: self.try_in.delete("1.0", "end"), width=80).pack(side="right", padx=8)
        self.try_pill = ctk.CTkLabel(top, text="", font=F(13, "bold"), corner_radius=14, height=30, width=10)
        self.try_pill.pack(side="right", padx=12)
        ctk.CTkLabel(page, text="Paste one report to test and fine-tune the active profile.", font=F(13),
                     text_color=MUTED).pack(anchor="w", pady=(0, 12))

        grid = ctk.CTkFrame(page, fg_color="transparent")
        grid.pack(fill="both", expand=True)
        grid.grid_columnconfigure((0, 1), weight=1, uniform="g")
        grid.grid_rowconfigure(0, weight=3)
        grid.grid_rowconfigure(1, weight=2)

        a = card(grid)
        a.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ctk.CTkLabel(a, text="REPORT TEXT", font=F(10, "bold"), text_color=MUTED).pack(anchor="w", padx=18, pady=(12, 0))
        self.try_in = ThemedText(a, undo=True)
        self.try_in.pack(fill="both", expand=True, padx=6, pady=(0, 10))
        self.try_in.bind("<Control-Return>", lambda e: (self.analyze_one(), "break")[1])

        b = card(grid)
        b.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        lg = ctk.CTkFrame(b, fg_color="transparent")
        lg.pack(fill="x", padx=18, pady=(12, 0))
        ctk.CTkLabel(lg, text="HIGHLIGHTED", font=F(10, "bold"), text_color=MUTED).pack(side="left")
        for fgbg, txt in ((HL_NEG, "negated"), (HL_UNC, "uncertain / history"), (HL_AFF, "counted")):
            if txt == "negated":
                ctk.CTkLabel(lg, text=f" {txt} ", font=F(11, "bold"), text_color=fgbg).pack(side="right", padx=3)
            else:
                ctk.CTkLabel(lg, text=f" {txt} ", font=F(11, "bold"), fg_color=fgbg[0], text_color=fgbg[1],
                             corner_radius=6).pack(side="right", padx=3)
        self.try_view = ThemedText(b, state="disabled")
        self.try_view.pack(fill="both", expand=True, padx=6, pady=(0, 10))

        c = card(grid)
        c.grid(row=1, column=0, columnspan=2, sticky="nsew", pady=(16, 0))
        self.try_expl = ThemedText(c, mono=True, state="disabled")
        self.try_expl.pack(fill="both", expand=True, padx=6, pady=8)

    # ------------------------------------------------------------ methods page
    def _page_methods(self, page):
        top = ctk.CTkFrame(page, fg_color="transparent")
        top.pack(fill="x")
        ctk.CTkLabel(top, text="Methods", font=F(26, "bold"), text_color=TEXT).pack(side="left")
        accent_button(top, "Copy paragraph", self._copy_methods, width=170).pack(side="right")
        ctk.CTkLabel(page, text="An auto-generated description of the active profile — adapt it for your manuscript.",
                     font=F(13), text_color=MUTED).pack(anchor="w", pady=(0, 12))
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
        self.out_label.configure(text=f"  {short_path(Path(p).name, 34)}")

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
                    self.after(0, self._progress, i, n)

            results = analyze_many(reports, prof, prog)
            self.after(0, lambda: self.status.configure(text="Writing Excel file…"))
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
        self.progress.set(i / max(n, 1))
        self.status.configure(text=f"Analysed {i:,} of {n:,} reports…")

    def _reset_run(self):
        self.run_btn.configure(state="normal", text="✦   Accio!   Run analysis")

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
            vals = (r.meta.get("MRN", r.report_id), r.meta.get("Accession", ""), r.meta.get("Report date", ""),
                    r.classification, f"{r.score:g}", concepts)
            if q and not any(q in str(v).lower() for v in vals):
                continue
            self.tree.insert("", "end", iid=str(i), values=vals, tags=(r.classification,))

    def _sort(self, c):
        items = [(self.tree.set(k, c), k) for k in self.tree.get_children("")]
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
        win = ctk.CTkToplevel(self, fg_color=BG)
        win.title(f"{APP_NAME} – {r.meta.get('MRN', r.report_id)}")
        win.geometry("960x760")
        head = ctk.CTkFrame(win, fg_color="transparent")
        head.pack(fill="x", padx=24, pady=(20, 10))
        ctk.CTkLabel(head, text=f"MRN {r.meta['MRN']}" if r.meta.get("MRN") else r.report_id, font=F(22, "bold"),
                     text_color=TEXT).pack(side="left")
        ctk.CTkLabel(head, text=f"  {r.classification}  ·  {r.score:g}  ", font=F(13, "bold"), corner_radius=14,
                     height=30, fg_color=CLS_BG[r.classification], text_color=CLS_FG[r.classification]).pack(
            side="left", padx=14)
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
        self.try_pill.configure(text=f"   {r.classification}  ·  {r.score:g}   ", fg_color=CLS_BG[r.classification],
                                text_color=CLS_FG[r.classification])
        show_explanation(self.try_expl, r)


def main():
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Accio.ClinicalText.1")
        except Exception:
            pass
    ctk.set_default_color_theme("blue")
    AccioApp().mainloop()


if __name__ == "__main__":
    main()
