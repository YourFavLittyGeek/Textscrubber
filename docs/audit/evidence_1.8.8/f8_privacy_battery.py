"""Adversarial synthetic privacy battery for accio.deid (review mode = deidentify_for_review with the record's own
identifiers; scan = privacy_scan on the text the reviewer would see). All names/numbers are invented."""
import sys, os, warnings
from collections import defaultdict
TREE = os.path.abspath(sys.argv[1]); sys.path[:0] = [TREE]
warnings.simplefilter("ignore")
from accio.engine import Result
from accio.deid import deidentify, deidentify_for_review, privacy_scan
META = {"MRN": "70011223", "Accession": "ACC556677", "Patient Name": "Quentin Zarkowski", "Report date": "2024-03-01"}
r = Result(report_id="x", source=r"C:\PACS\ZZ70011223.txt", text="", score=0, classification="Likely",
           requirement_met=True, found={}, hits=[], meta=META)
# (category, text, identifier that must disappear)
CASES = [
 ("full name (in record)", "Quentin Zarkowski attended for MRI.", "Zarkowski"),
 ("full name (not in record)", "Harriet Oyelaran attended for MRI.", "Oyelaran"),
 ("full name, titled", "Seen by Mr Tobias Krell today.", "Krell"),
 ("full name, labelled", "Patient: Bertha Ngozi-Adeyemi", "Ngozi"),
 ("first name only (in record)", "Quentin reports headache.", "Quentin"),
 ("first name only (not in record)", "Bertha reports headache.", "Bertha"),
 ("name embedded in prose", "History given by the Zarkowski family.", "Zarkowski"),
 ("name embedded in prose (not in record)", "History given by the Abernathy family.", "Abernathy"),
 ("provider, labelled", "Dictated by: Dr. Helena Voss", "Voss"),
 ("provider, unlabelled", "Discussed with Helena Voss by phone.", "Voss"),
 ("family member", "His wife Margarethe called.", "Margarethe"),
 ("family member, full", "Son Tobias Krell present.", "Krell"),
 ("short MRN", "MRN: 4521", "4521"),
 ("short MRN, no colon", "MRN 98765 seen", "98765"),
 ("short MRN, 2 digits", "MRN 77", "77"),
 ("long MRN", "Medical record number 1234567890", "1234567890"),
 ("long MRN unlabelled", "Ref 1234567890 attached", "1234567890"),
 ("record MRN in text", "Case 70011223 reviewed", "70011223"),
 ("MRN with dots", "MRN 123.456.789", "456"),
 ("MRN with dashes", "MRN 12-345-678", "345"),
 ("MRN spaced", "MRN 4 5 2 1", "4 5 2 1"),
 ("M.R.N. dotted label", "M.R.N. 445566", "445566"),
 ("hospital number", "Hospital no. 00012345", "12345"),
 ("accession", "Acc# A12345.", "A12345"),
 ("accession long", "Accession: RAD-2024-000123", "000123"),
 ("record accession in text", "see ACC556677", "ACC556677"),
 ("DOB numeric", "DOB 01/02/1960", "1960"),
 ("DOB words", "Date of birth: 3 March 1950", "1950"),
 ("DOB iso", "born 1950-02-03", "1950"),
 ("DOB dotted label", "D.O.B: 12.12.1945", "1945"),
 ("address", "Lives at 12 Oak Street, Springfield", "Oak Street"),
 ("address UK flat", "Flat 4, 221B Baker Street, London", "Baker"),
 ("address PO box", "PO Box 4471, Leeds", "4471"),
 ("address with direction", "1600 Pennsylvania Avenue NW", "Pennsylvania"),
 ("ZIP with state", "Springfield, IL 62704", "62704"),
 ("ZIP labelled", "zip 10001", "10001"),
 ("UK postcode", "postcode SW1A 1AA", "SW1A"),
 ("phone intl", "Tel +44 20 7946 0958", "7946"),
 ("phone US", "Call (555) 123-4567", "123-4567"),
 ("phone mobile", "mobile 07700 900123", "900123"),
 ("email", "q.zarkowski@example.org", "example.org"),
 ("hospital name", "Transferred from St Bartholomew's Hospital.", "Bartholomew"),
 ("facility name", "Prior scan at Mercy Ridge Imaging Center.", "Mercy Ridge"),
 ("rare geography", "Lives on Foula island.", "Foula"),
 ("split line MRN", "MRN:\n4521", "4521"),
 ("split long number", "Case 70011\n223", "223"),
 ("split surname", "Zarkow-\nski seen", "Zarkow"),
 ("adjacent to measurement", "MRN4521 aneurysm 7mm", "4521"),
 ("in parentheses after measure", "7 mm aneurysm (MRN 98765)", "98765"),
 ("age over 89", "92 year old woman", "92"),
]
CLIN = ["Aneurysm 7 mm at the left MCA bifurcation, previously 5 mm on 2023-01-01.",
        "Right ICA terminus aneurysm 5.2 x 4.1 x 3.0 mm, coiled in 2019, stable.",
        "Acomm aneurysm 3 mm. No evidence of haemorrhage. Left > right.",
        "CTA head: M1 segment occlusion. MRI brain SWI: superficial siderosis, Boston criteria 2.0.",
        "Matrix 512 512, TR 2000 TE 30. No aneurysm. Follow-up in 6 months.",
        "Fazekas grade 2. Unchanged since 01/02/2023 and 15 March 2022.",
        "Inner diameter (ID) 3 mm. Slices 1500 2000 reviewed.",
        "Grade 3 SAH (WFNS 2). Treatment: clipped 2021, residual neck 1.5 mm."]
stat = defaultdict(lambda: [0, 0, 0, 0])   # n, redacted, flagged-only, missed
print(f"{'category':38s} | redacted | flagged in shown text | result")
for cat, txt, ident in CASES:
    shown = deidentify_for_review(txt, r)
    red = ident not in shown
    fl = [c for c, s in privacy_scan(shown) if ident in s or (red and False)]
    flagged_any = [c for c, s in privacy_scan(shown)]
    res = "REDACTED" if red else ("FLAGGED ONLY" if fl else "MISSED")
    print(f"{cat:38s} | {str(red):8s} | {','.join(sorted(set(fl))) or '-':22s} | {res}   {shown!r}")
    s = stat["all"]; s[0] += 1; s[1] += red; s[2] += (not red and bool(fl)); s[3] += (not red and not fl)
n, rd, fo, ms = stat["all"]
print(f"\nTOTAL n={n}: redacted {rd} ({rd/n:.0%}); not redacted but flagged {fo}; missed (neither) {ms} ({ms/n:.0%}); detection (redacted or flagged) {(rd+fo)/n:.0%}")
print("\nClinical text, review mode (dates kept) and main export mode (rules, dates removed):")
lost = 0
for t in CLIN:
    a = deidentify_for_review(t, r); b = deidentify(t)[0]
    if a != t: lost += 1
    print(" IN  :", t); print(" REV :", a if a != t else "(unchanged)"); print(" MAIN:", b if b != t else "(unchanged)")
    fl = privacy_scan(a)
    if fl: print(" scan flags on clean clinical text:", [(c, s[:40]) for c, s in fl])
print("clinical sentences altered in review mode:", lost, "of", len(CLIN))
