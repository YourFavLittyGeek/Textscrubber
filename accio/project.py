"""Save / open an Accio project: results, labels and settings in one file (.accio)."""
from __future__ import annotations

import gzip
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from . import __version__
from .engine import Hit, Result

AUTOSAVE_NAME = "last_session.accio"


def save_project(path, results, profile, extra: dict | None = None):
    data = {
        "accio_version": __version__, "saved": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "profile": profile.to_dict() if profile else None,
        "results": [asdict(r) for r in results],
        **(extra or {}),
    }
    tmp = Path(str(path) + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
    tmp.replace(path)          # atomic: a crash never leaves a half-written project
    return path


def load_project(path):
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        data = json.load(fh)
    results = []
    for d in data.get("results", []):
        hits = [Hit(**h) for h in d.pop("hits", [])]
        results.append(Result(hits=hits, **d))
    data["results"] = results
    return data
