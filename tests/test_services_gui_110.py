"""1.10 Phase 1: the desktop window goes through accio.services and shows the service's errors; a refused
operation changes nothing in the window's state. Needs tkinter / customtkinter (skipped otherwise).
Synthetic data only."""
from accio import services as S
from accio.research import DESIGN_ACCIO, REVIEW_ID, collect_label_states
from test_integrity_186 import _app, _gui, cohort


def _spy(monkeypatch, name, exc=None, ret=None):
    calls = []

    def f(*a, **k):
        calls.append((a, k))
        if exc:
            raise exc
        return ret
    monkeypatch.setattr(S, name, f)
    return calls


def test_learn_profile_goes_through_services_and_shows_refusal(monkeypatch):
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    calls = _spy(monkeypatch, "learn_profile", S.RefusedError("Choose the reference standard first"))
    app.learn_profile()
    assert len(calls) == 1 and msgs[-1][0] == "showerror" and "reference standard first" in msgs[-1][1]


def test_learn_profile_input_error_is_a_warning(monkeypatch):
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    _spy(monkeypatch, "learn_profile", S.InputError("Need at least 10 labelled reports"))
    app.learn_profile()
    assert msgs[-1][0] == "showwarning" and "10 labelled" in msgs[-1][1]


def test_save_validation_refused_without_reference_never_asks_for_a_file(monkeypatch):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    app.current_profile = lambda: object()
    app.rater2_states, app.reference_choice = {"labels": {}}, None
    asked = []
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **k: asked.append(k) or "")
    app.save_validation()
    assert not asked and msgs[-1][0] == "showerror" and "NOT saved" in msgs[-1][1]


def test_save_validation_locked_file_is_shown(monkeypatch, tmp_path):
    g = _gui()
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    app.current_profile = lambda: object()
    monkeypatch.setattr(g.filedialog, "asksaveasfilename", lambda **k: str(tmp_path / "v.xlsx"))
    _spy(monkeypatch, "save_validation_report", S.FileLockedError("Cannot write the file — is it open in Excel?"))
    app.save_validation()
    assert msgs[-1][0] == "showerror" and "open in Excel" in msgs[-1][1]
    assert not [m for m in msgs if m[0] == "open"]


def test_labels_loaded_service_error_keeps_previous_state(monkeypatch):
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    calls = _spy(monkeypatch, "load_reviewer_labels", S.IntegrityError("key does not match"))
    monkeypatch.setattr(_gui().filedialog, "askopenfilename", lambda **k: "key.xlsx")
    st = collect_label_states([("RV-0001", "1")])
    app._labels_loaded(st["labels"], REVIEW_ID, 0, DESIGN_ACCIO, "D", workbook={}, states=st)
    assert calls and msgs[-1][0] == "showerror" and "NOT loaded" in msgs[-1][1]
    assert app.val == {"sentinel": True} and app.labels1 == {"previous": True}


def test_set_reference_service_error_keeps_reference(monkeypatch):
    msgs = []
    app = _app(monkeypatch, cohort(), msgs)
    app.rater1, app.rater2_states, app.reference_choice = {"key": REVIEW_ID}, {"labels": {}}, "before"
    _spy(monkeypatch, "apply_reference", S.InputError("no adjudication imported"))
    assert app.set_reference("Adjudicated reference (agreed labels + adjudicated disagreements)") is False
    assert msgs[-1][0] == "showerror" and "not changed" in msgs[-1][1]
    assert app.reference_choice == "before" and app.val == {"sentinel": True}
