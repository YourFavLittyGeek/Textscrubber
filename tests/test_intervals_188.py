"""1.8.8 F4: an interval that cannot describe the uncertainty is reported as "Not estimable" with the reason.
Reporting only: estimates and interval values are exactly those of the 1.8.3 / 1.8.7 methods."""
import pytest

from accio.export import _fmt_ci, _pct
from accio.research import (_boot_ci, kappa_interval_status, rater_agreement, weighted_interval_status, wilson)
from test_agreement_187 import pairs

CATS = ("Positive", "Negative", "Indeterminate")


def test_perfect_agreement_gives_degenerate_bootstrap_not_a_zero_width_ci():
    s1, s2, units = pairs(("P", "P", 10), ("N", "N", 10))
    ag = rater_agreement(s1, s2, units)
    k, lo, hi = ag["3-category kappa"]
    assert (k, lo, hi) == (1.0, 1.0, 1.0)                                  # values unchanged ...
    st = ag["interval status"]["3-category kappa"]
    assert st.startswith("Not estimable: degenerate bootstrap")            # ... but not presented as an interval
    assert "1.000–1.000" not in _fmt_ci(ag["3-category kappa"], st) and "not estimable" in _fmt_ci(
        ag["3-category kappa"], st)


def test_mixed_agreement_interval_is_estimable_and_unchanged():
    s1, s2, units = pairs(("P", "P", 12), ("N", "N", 10), ("P", "N", 3), ("N", "P", 2), ("I", "P", 2))
    ag = rater_agreement(s1, s2, units)
    assert ag["interval status"] == {"3-category kappa": "", "binary kappa": ""}
    p3 = [(a, b) for _u, a, b in ag["per_unit"] if a in CATS and b in CATS]
    assert ag["3-category kappa"][1:] == _boot_ci(p3, CATS)               # same seed, same resamples


@pytest.mark.parametrize("spec,reason", [
    ((("P", "P", 1),), "fewer than 2 units"),
    ((("P", "P", 6),), "undefined (all answers fall in one category"),
    ((("P", "P", 3), ("N", "N", 1)), "more than 10 % of bootstrap resamples"),
])
def test_insufficient_information_reasons(spec, reason):
    s1, s2, units = pairs(*spec)
    ag = rater_agreement(s1, s2, units)
    assert reason in ag["interval status"]["3-category kappa"]


def test_weighted_interval_status():
    assert weighted_interval_status([], 1000).startswith("Not estimable: undefined in every resample")
    assert "more than 10 %" in weighted_interval_status([0.5] * 800 + [0.6] * 50, 1000)
    assert "degenerate" in weighted_interval_status([1.0] * 1000, 1000)
    assert weighted_interval_status([0.9, 1.0] * 500, 1000) == ""          # boundary with width: legitimate


def test_wilson_boundary_is_a_legitimate_interval():
    p, lo, hi = wilson(10, 10)                                             # 100 %, CI about 72–100 %
    assert p == 1.0 and hi == pytest.approx(1.0) and lo < 0.8
    assert _pct((p, lo, hi)) == f"100.0%  ({lo:.1%}–100.0%)"


def test_weighted_rendering_with_status():
    out = _pct((1.0, 1.0, 1.0), "Not estimable: degenerate bootstrap - every resample gave 100.0%")
    assert out.startswith("100.0%") and "not estimable" in out and "100.0%–100.0%" not in out


def test_status_function_matches_production():
    s1, s2, units = pairs(("P", "P", 10), ("N", "N", 10))
    ag = rater_agreement(s1, s2, units)
    p3 = [(a, b) for _u, a, b in ag["per_unit"] if a in CATS and b in CATS]
    assert kappa_interval_status(p3, CATS, ag["3-category kappa"][0]) == ag["interval status"]["3-category kappa"]
