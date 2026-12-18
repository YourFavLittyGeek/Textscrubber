"""Where Accio keeps its files, and the user's settings. No GUI toolkit (used by the desktop and the web app)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path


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
