"""1.8.8 F8/F10: redaction rules. Identifiers the 1.8.7 audit found leaking are removed; clinically important
numbers (matrix sizes, slice counts, sequence parameters, measurements, inner diameter) are kept.
All names and numbers are invented. Rule-based: this proves the listed cases only, never complete removal."""
import pytest

from accio.deid import deidentify, privacy_scan

LEAKS = [  # (text, fragment that must disappear)
    ("MRN 77", "77"),                                    # 2-digit record number
    ("MRN 123.456.789", "456"),                          # dotted
    ("MRN 12-345-678", "345"),                           # hyphenated
    ("MRN 4 5 2 1", "4 5 2 1"),                          # spaced
    ("MRN4521 aneurysm 7mm", "4521"),                    # no separator
    ("M.R.N. 445566", "445566"),                         # dotted label
    ("Accession: RAD-2024-000123", "000123"),
    ("Hospital no. 00012345", "12345"),
    ("q.zarkowski@example.org", "example.org"),          # whole address, also when a known name is inside
    ("PO Box 4471, Leeds", "4471"),
    ("Tel +44 20 7946 0958", "7946"),
    ("Call (555) 123-4567", "123-4567"),
    ("mobile 07700 900123", "900123"),
    ("phone: 555 123 4567", "4567"),
    ("Contact 0161 496 0000 today", "496 0000"),
    ("ext. 4421", "4421"),
    ("ref 123.456.789", "456"),
]


@pytest.mark.parametrize("text,frag", LEAKS)
def test_identifier_removed(text, frag):
    clean = deidentify(text, keep_dates=True, known=["70011223"], known_names=["Quentin Zarkowski"])[0]
    assert frag not in clean, clean


CLINICAL = [
    "Matrix 512 512, TR 2000 TE 30. No aneurysm.",
    "Slices 1500 2000 reviewed.",
    "Inner diameter (ID) 3 mm.",
    "Aneurysm 5.2 x 4.1 x 3.0 mm at the left MCA bifurcation.",
    "Field strength 1.5 T; 3T follow-up. b=1000, ADC 0.6.",
    "Series 3 Image 45. DLP 1500 mGy cm, CTDIvol 45.2.",
    "Grade 3 SAH (WFNS 2), clipped 2021, residual neck 1.5 mm.",
    "Matrix 512 x 512, FOV 220 mm, slice 0.5 mm, 300 images.",
    "Segments M1 and A1; C4 to C7 normal.",
    "Previously 5 mm on 2023-01-01, now 7 mm (15 March 2024).",
    "Hounsfield units 40 60 80 in three regions.",
    "Volume 12 345 voxels.",
]


@pytest.mark.parametrize("text", CLINICAL)
def test_clinical_numbers_kept_in_review_mode(text):
    assert deidentify(text, keep_dates=True)[0] == text


def test_dates_still_removed_outside_review_mode():
    assert "2023" not in deidentify("Previously 5 mm on 2023-01-01.")[0]


def test_privacy_scan_still_flags_unknown_names():
    assert any(c == "possible name" for c, _ in privacy_scan("Discussed with Helena Voss by phone."))
