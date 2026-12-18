"""1.8.7: one authoritative identity translation. Every public label-import entry point refuses a coded
workbook that is not proven to belong to its key, and none falls back to MRN matching."""
import re
from pathlib import Path

import pytest

import accio
from accio.research import (MAPPING_DIGEST, REVIEW_ID, DESIGN_ACCIO, KeyMismatchError, collect_label_states,
                            read_design, translate_labels, translate_states, translate_verified)
from test_integrity_186 import _app, _gui, cohort, code_of, export, wb_info


@pytest.fixture
def pair(tmp_path):
    res = cohort()
    s, d, w, k = export(tmp_path, res, ["a1", "b1"], "A.xlsx")
    _s2, d2, w2, k2 = export(tmp_path, res, ["e1", "c1"], "B.xlsx")
    return res, d, w, k, k2


def _labels():
    return {"RV-0001": True, "RV-0002": False}


def test_translate_verified_refuses_wrong_key(pair):
    _res, _d, w, _k, k2 = pair
    with pytest.raises(KeyMismatchError):
        translate_verified(_labels(), read_design(k2), wb_info(w))


def test_translate_states_refuses_wrong_key(pair):
    _res, _d, w, _k, k2 = pair
    st = collect_label_states([("RV-0001", "1"), ("RV-0002", "I")])
    with pytest.raises(KeyMismatchError):
        translate_states(st, read_design(k2), wb_info(w))


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
def test_legacy_translate_labels_refuses_codes_without_provenance(pair):
    _res, _d, w, k, k2 = pair
    for key in (k, k2):                                   # even the RIGHT key: provenance is required
        with pytest.raises(KeyMismatchError):
            translate_labels(_labels(), read_design(key))
    with pytest.raises(KeyMismatchError):                 # with provenance it is the verified path
        translate_labels(_labels(), read_design(k2), wb_info(w))
    code = code_of(k)
    assert translate_labels({code["M111"]: True}, read_design(k), wb_info(w)) == {"M111": True}


def test_legacy_translate_labels_warns_and_keeps_mrn_keys():
    legacy = {"Design ID": "OLD", "crosswalk_rows": [], "crosswalk": {}}
    with pytest.warns(DeprecationWarning):
        assert translate_labels({"M111": True}, legacy) == {"M111": True}


def test_gui_first_and_second_reviewer_refuse_wrong_key(pair, monkeypatch):
    res, d, w, k, k2 = pair
    msgs = []
    app = _app(monkeypatch, res, msgs)
    g = _gui()
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k2))
    st = collect_label_states([("RV-0001", "1"), ("RV-0002", "0")])
    app._labels_loaded(st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, d["Design ID"], workbook=wb_info(w), states=st)
    assert msgs[-1][0] == "showerror" and app.val == {"sentinel": True}
    monkeypatch.setattr(g.filedialog, "askopenfilename", lambda **kw: str(k))
    app._labels_loaded(st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, d["Design ID"], workbook=wb_info(w), states=st)
    assert "inter_rater" not in app.val
    wrong = dict(wb_info(w), **{MAPPING_DIGEST: "0" * 24})
    app._rater2_loaded(st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, d["Design ID"], workbook=wrong, states=st)
    assert msgs[-1][0] == "showerror" and "inter_rater" not in app.val


def test_no_second_identity_translation_in_the_code():
    """Only research.translate_verified turns review codes into internal IDs: no other production code reads
    the crosswalk mapping to translate."""
    src_dir = Path(accio.__file__).parent
    hits = []
    for f in src_dir.glob("*.py"):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"""\[["']crosswalk["']\]|\.get\(["']crosswalk["']\)|review_codes\(""", line):
                hits.append(f"{f.name}:{i}")
    allowed = {"research.py"}                       # read_design builds it; translate_* / review_codes use it
    gui_uses = [h for h in hits if not h.startswith(tuple(allowed))]
    # the GUI may look up codes only to WRITE them (adjudication), never to translate labels
    # 1.10 Phase 1: the adjudication code-writing moved unchanged from gui.py into accio/services.py; the same
    # rule applies there, and it is confined to the two adjudication functions (never label translation).
    assert all(h.startswith(("gui.py", "services.py")) for h in gui_uses), gui_uses
    import ast
    tree = ast.parse((src_dir / "services.py").read_text(encoding="utf-8"))
    spans = {n.name: (n.lineno, n.end_lineno) for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    adj = [spans[n] for n in ("adjudication_shown_ids", "import_adjudication")]
    for h in gui_uses:
        if h.startswith("services.py"):
            ln = int(h.split(":")[1])
            assert any(a <= ln <= b for a, b in adj), h
    assert "translate_labels" not in (src_dir / "services.py").read_text(encoding="utf-8")
    assert "translate_labels" not in (src_dir / "gui.py").read_text(encoding="utf-8")   # no tkinter needed
