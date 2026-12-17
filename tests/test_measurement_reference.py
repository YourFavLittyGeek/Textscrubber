"""Measurement reference set: every value is compared exactly (value AND location). Cases marked
known_limitation are expected to fail and are reported, not hidden."""
import json
from pathlib import Path

import pytest

from accio.engine import Profile, analyze

ROOT = Path(__file__).resolve().parent.parent
CASES = json.loads((ROOT / "tests/reference/measurements_aneurysm.json").read_text())
PROFILE = Profile.load(ROOT / "profiles/Intracranial aneurysm (example).json")
NAME = "Largest aneurysm size (mm)"


def by_location(text):
    r = analyze(text, PROFILE)
    return {k.split(" @ ", 1)[1]: v for k, v in r.measures.items() if k.startswith(NAME + " @ ")}


@pytest.mark.parametrize("case", CASES, ids=[c["text"][:40] for c in CASES])
def test_reference_case(case):
    if case.get("known_limitation"):
        pytest.xfail(case["known_limitation"])
    assert by_location(case["text"]) == case["expect"]


def test_every_value_has_evidence():
    r = analyze("Right MCA aneurysm 8 mm, ACOM aneurysm 3 mm.", PROFILE)
    ev = [e for e in r.measure_evidence if e["Measurement"] == NAME]
    assert {(e["Location"], e["Value"]) for e in ev} == {("Right MCA", 8), ("ACOM", 3)}
    assert all(e["Sentence"] and e["Location from"] == "same sentence" for e in ev)
