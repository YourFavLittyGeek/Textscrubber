"""Regression tests for the defects fixed in the v1.4 engineering audit (see docs/audit/BUG_REGISTER.md).
Each test names its bug ID."""
import codecs
import csv
import json
import random
import tempfile
import time
import unittest
from pathlib import Path

from accio.engine import Profile, analyze, analyze_many, matching_view
from accio.export import MAX_CELL, TRUNC_NOTE, export
from accio.ingest import decode_bytes, read_rtf, read_table, read_text_file
from accio.research import date_key, inter_rater, match_labels, norm_id, patient_rollup, validate, DESIGN_ACCIO
from accio.research import strata_rows

ROOT = Path(__file__).resolve().parents[1]
P = Profile.load(ROOT / "profiles" / "Inflammatory CAA.json")
TMP = Path(tempfile.mkdtemp())


def statuses(text):
    return [(h.term, h.status) for h in analyze(text, P).hits]


class TextIntegrity(unittest.TestCase):
    def test_B01_cr_line_endings_keep_sections(self):
        crlf = analyze("FINDINGS:\r\nNo microhemorrhages.\r\nIMPRESSION:\r\nVasogenic edema.", P)
        cr = analyze("FINDINGS:\rNo microhemorrhages.\rIMPRESSION:\rVasogenic edema.", P)
        self.assertEqual((cr.score, cr.classification), (crlf.score, crlf.classification))
        self.assertEqual(cr.hits[-1].section, "impression")

    def test_B02_bom_and_fullwidth_colon_headers(self):
        for t in ("﻿IMPRESSION: Vasogenic edema.", "IMPRESSION： Vasogenic edema."):
            self.assertEqual(analyze(t, P).hits[0].section, "impression", repr(t))

    def test_B03_invisible_characters_inside_terms(self):
        for t in ("Vaso​genic edema.", "micro­hemorrhages.", "Vasogenic⁠ edema."):
            self.assertTrue(analyze(t, P).hits, repr(t))

    def test_B04_unicode_dashes(self):
        self.assertTrue(analyze("micro–hemorrhages", P).hits)
        self.assertTrue(analyze("micro‑hemorrhages", P).hits)

    def test_B03_original_text_never_altered(self):
        t = "﻿FINDINGS:\r\nVaso​genic edema – micro­hemorrhages.\r\n"
        r = analyze(t, P)
        self.assertEqual(r.text, t)
        for h in r.hits:                          # offsets point into the ORIGINAL text
            self.assertEqual(t[h.start:h.end], h.term)
        self.assertIn("​", r.hits[0].term)

    def test_matching_view_index_maps_back(self):
        t = "a​b­c﻿d"
        view, idx = matching_view(t)
        self.assertEqual(view, "abcd")
        self.assertEqual([t[i] for i in idx[:-1]], list("abcd"))

    def test_property_random_text_offsets(self):
        rng = random.Random(11)
        alphabet = list("abc edema vasogenic microhemorrhages no.,?:\n\r\t") + ["​", "­", " ",
                                                                               "–", "﻿", "é", "🧠"]
        for _ in range(400):
            t = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 200)))
            r = analyze(t, P)
            self.assertEqual(r.text, t)
            for h in r.hits:
                self.assertEqual(t[h.start:h.end], h.term)
            self.assertEqual(analyze(t, P).score, r.score)          # deterministic

    def test_emoji_rtl_multilingual_do_not_crash(self):
        for t in ("التقرير 🧠 Vasogenic edema", "浮腫 vasogenic edema 👨‍👩‍👧", "Ödem — vasogenic edema"):
            self.assertTrue(analyze(t, P).hits)


class ContextRules(unittest.TestCase):
    def test_B05_question_in_earlier_sentence(self):
        self.assertEqual(statuses("Is this new? Vasogenic edema is present.")[0][1], "affirmed")

    def test_B05_question_mark_in_url(self):
        self.assertEqual(statuses("See http://x.org/a?b=1 vasogenic edema.")[0][1], "affirmed")

    def test_B05_query_shorthand_still_uncertain(self):
        self.assertEqual(statuses("IMPRESSION: ?CAA-ri.")[0][1], "uncertain")
        self.assertEqual(statuses("Vasogenic edema?")[0][1], "uncertain")

    def test_B06_negation_scope_ends_at_there_is(self):
        self.assertEqual(statuses("No acute infarct is seen and there is vasogenic edema.")[0][1], "affirmed")
        self.assertEqual(statuses("No microhemorrhages and there is no vasogenic edema.")[1][1], "negated")

    def test_negated_list_still_negated(self):
        st = statuses("No hemorrhage, mass effect, superficial siderosis or vasogenic edema.")
        self.assertTrue(all(s == "negated" for _t, s in st))


class Performance(unittest.TestCase):
    def test_B07_large_single_report_is_linear(self):
        big = "Findings: lobar microhemorrhages without edema. " * 20000      # ~1 MB, 20,000 hits
        t = time.perf_counter()
        analyze(big, P)
        self.assertLess(time.perf_counter() - t, 6)   # was 9.5 s (quadratic de-duplication)

    def test_B08_export_is_linear(self):
        txt = (ROOT / "samples" / "reports" / "MRI_001.txt").read_text()
        res = analyze_many([(str(i), "", txt, {"MRN": str(i)}) for i in range(2000)], P)
        t = time.perf_counter()
        export(res, P, TMP / "perf.xlsx")
        self.assertLess(time.perf_counter() - t, 10)  # was ~13 s per 1,000 rows and growing quadratically


class ExportIntegrity(unittest.TestCase):
    def test_B09_control_characters_do_not_break_export(self):
        res = analyze_many([("1", "", "Vasogenic edema\x0b with \x01 microhemorrhages", {"MRN": "1"})], P)
        export(res, P, TMP / "ctl.xlsx")
        from openpyxl import load_workbook
        self.assertIn("Results", load_workbook(TMP / "ctl.xlsx").sheetnames)

    def test_B10_truncation_is_marked(self):
        res = analyze_many([("1", "", "vasogenic edema " + "x" * 40000, {"MRN": "1"})], P)
        export(res, P, TMP / "long.xlsx")
        from openpyxl import load_workbook
        ws = load_workbook(TMP / "long.xlsx")["Results"]
        cell = str(ws.cell(row=2, column=ws.max_column).value)
        self.assertTrue(cell.endswith(TRUNC_NOTE))
        self.assertLessEqual(len(cell), 32767)

    def test_formula_injection_blocked(self):
        res = analyze_many([("1", "", "=HYPERLINK(\"http://x\")", {"MRN": "=1+1"})], P)
        export(res, P, TMP / "f.xlsx")
        from openpyxl import load_workbook
        c = load_workbook(TMP / "f.xlsx")["Results"]["A2"]
        self.assertEqual((c.value, c.data_type), ("=1+1", "s"))


class SamplingWeights(unittest.TestCase):
    """Worked example: 10,000 reports (100 Likely / 400 Possible / 9,500 Unlikely), stratified sample."""
    def _val(self):
        from accio.engine import Result
        R = lambda i, c: Result(str(i), "", "", 0, c, True, {}, [], {"Accession": f"A{i}"})
        res = ([R(i, "Likely") for i in range(100)] + [R(100 + i, "Possible") for i in range(400)]
               + [R(500 + i, "Unlikely") for i in range(9500)])
        lab = {**{f"A{i}": i < 45 for i in range(50)}, **{f"A{100 + i}": i < 20 for i in range(50)},
               **{f"A{500 + i}": i < 2 for i in range(100)}}
        st = strata_rows({"Likely": 100, "Possible": 400, "Unlikely": 9500}, {"Likely": 50, "Possible": 50, "Unlikely": 100})
        return validate(res, lab, "Accession", design=DESIGN_ACCIO, provenance={"verified": True, "strata": st})

    def test_unweighted_overstates_sensitivity(self):
        v = self._val()
        self.assertAlmostEqual(v["lenient"]["Sensitivity"][0], 65 / 67, places=3)
        # 2 missed of 100 sampled Unlikely stand for 190 missed in the cohort: TP 90+160=250, FN 190
        self.assertAlmostEqual(v["lenient_w"]["FN"], 190)
        self.assertAlmostEqual(v["lenient_w"]["Sensitivity"][0], 250 / 440, places=4)
        lo, hi = v["lenient_w"]["Sensitivity"][1:]
        self.assertTrue(lo < 250 / 440 <= hi)

    def test_weights(self):
        v = self._val()
        self.assertEqual(v["weights"], {"Likely": 2.0, "Possible": 8.0, "Unlikely": 95.0})

    def test_unsampled_class_gives_note(self):
        from accio.engine import Result
        R = lambda i, c: Result(str(i), "", "", 0, c, True, {}, [], {"Accession": f"A{i}"})
        v = validate([R(1, "Likely"), R(2, "Unlikely")], {"A1": True}, "Accession", design=DESIGN_ACCIO,
                     provenance={"verified": True, "strata": strata_rows({"Likely": 1, "Unlikely": 1}, {"Likely": 1, "Unlikely": 1})})
        self.assertNotIn("strict_w", v)
        self.assertIn("Unlikely", v["weighted_note"])

    def test_random_sample_unchanged(self):
        from accio.engine import Result
        R = lambda i, c: Result(str(i), "", "", 0, c, True, {}, [], {"Accession": f"A{i}"})
        res = [R(i, ("Likely", "Possible", "Unlikely")[i % 3]) for i in range(30)]
        v = validate(res, {f"A{i}": i % 2 == 0 for i in range(30)}, "Accession", design=DESIGN_ACCIO,
                     provenance={"verified": True, "strata": strata_rows(*[{c: 10 for c in ("Likely", "Possible", "Unlikely")}] * 2)})
        self.assertAlmostEqual(v["strict_w"]["Sensitivity"][0], v["strict"]["Sensitivity"][0])

    def test_export_has_corrected_table(self):
        from accio.export import export_validation
        from openpyxl import load_workbook
        export_validation(self._val(), P, TMP / "val.xlsx")
        col = [c.value for c in load_workbook(TMP / "val.xlsx")["Validation"]["A"]]
        self.assertIn("Corrected for sampling", col)


class Blinding(unittest.TestCase):
    def test_B26_review_file_has_no_answers(self):
        from accio.export import export_review
        from openpyxl import load_workbook
        res = analyze_many([(str(i), "", "IMPRESSION: CAA-related inflammation.", {"MRN": str(i)})
                            for i in range(5)], P)
        from accio.research import sampling_design
        d = sampling_design(res, res, {"Likely": 5}, 1, "patient", "exclude_confirmed")
        # 1.8.5: patient-level export needs the design, the full results and the policy (fails closed otherwise)
        path, key = export_review(res, TMP / "review.xlsx", d, res, "exclude_confirmed")
        wb = load_workbook(path)
        self.assertEqual(wb.sheetnames, ["Patient labels", "Reports", "Protocol", "About"])
        cells = " ".join(str(c.value) for ws in wb.worksheets for row in ws.iter_rows() for c in row)
        self.assertNotIn("Likely", cells)
        self.assertEqual(load_workbook(key)["Accio key"]["F2"].value, "Likely")


class Ingest(unittest.TestCase):
    def test_B11_utf16_text(self):
        p = TMP / "u16.txt"
        p.write_bytes(codecs.BOM_UTF16_LE + "Vasogenic œdema — ok".encode("utf-16-le"))
        self.assertEqual(read_text_file(p), "Vasogenic œdema — ok")

    def test_decode_utf8_and_cp1252(self):
        self.assertEqual(decode_bytes("café".encode("utf-8")), "café")
        self.assertEqual(decode_bytes("café".encode("cp1252")), "café")

    def test_B12_rtf_body_kept(self):
        rtf = (r"{\rtf1\ansi{\fonttbl{\f0 Arial;}}\f0 FINDINGS: Vasog\'e9nic edema.\par IMPRESSION: CAA"
               + "\\" + "u8211?ri.}")
        out = read_rtf(rtf)
        self.assertIn("Vasogénic edema.", out)
        self.assertIn("\nIMPRESSION: CAA–ri.", out)
        self.assertNotIn("Arial", out)

    def test_B13_csv_multiline_cells(self):
        p = TMP / "m.csv"
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["MRN", "Report"])
            w.writerow(["001", "FINDINGS:\r\nNo bleed.\r\nIMPRESSION:\r\nVasogenic edema."])
            w.writerow(["002", "Normal study."])
        rows = list(read_table(p, "Report", "MRN"))
        self.assertEqual(len(rows), 2)
        self.assertIn("IMPRESSION:", rows[0][2])
        self.assertIn(" ", rows[1][2])               # splitlines() used to split here

    def test_B14_duplicate_headers(self):
        p = TMP / "d.csv"
        p.write_text("MRN,Report,Report\n1,old addendum,Vasogenic edema\n", encoding="utf-8")
        rows = list(read_table(p, "Report (2)", "MRN"))
        self.assertEqual(rows[0][2], "Vasogenic edema")


class Research(unittest.TestCase):
    def _res(self):
        pos = "IMPRESSION: Vasogenic edema with lobar microhemorrhages. CAA-related inflammation."
        rs = [("A1", "", "Normal MRI.", {"MRN": "001234"}), ("A2", "", pos, {"MRN": "001234"}),
              ("B1", "", "Normal MRI.", {"MRN": "555"})]
        return analyze_many(rs, P)

    def test_B15_patient_counted_once_with_best_report(self):
        m = match_labels(self._res(), {"1234": True, "555": False}, "MRN")
        self.assertEqual(len(m), 2)
        self.assertEqual(validate(self._res(), {"1234": True, "555": False}, "MRN")["strict"]["FN"], 0)

    def test_B16_leading_zero_ids_match(self):
        self.assertEqual(norm_id("001234"), norm_id(1234))
        self.assertEqual(norm_id(" acc12 "), norm_id("ACC12"))

    def test_B17_inter_rater_uses_best_report(self):
        ir = inter_rater(self._res(), {"1234": True, "555": False}, {"1234": True, "555": False}, "MRN")
        self.assertEqual(ir["n"], 2)
        self.assertAlmostEqual(ir["Accio (Likely+Possible) vs Reviewer 1"], 1.0)

    def test_B18_text_dates_sort_chronologically(self):
        # v1.8: ambiguous dates are no longer guessed; with the column's format known they sort correctly
        from accio.dates import DMY, normalize_report_dates
        self.assertEqual(date_key("04/03/2026"), "")
        self.assertLess(date_key("2025-12-31"), date_key("13/1/2026"))
        reps, _info = normalize_report_dates(
            [("x", f"s{i}", "IMPRESSION: CAA-related inflammation. Vasogenic edema, microbleeds.",
              {"MRN": "9", "Report date": d}) for i, d in enumerate(("04/03/2026", "28/02/2026"))], DMY)
        rs = analyze_many(reps, P)
        self.assertEqual(patient_rollup(rs)[0]["First Likely date"], "2026-02-28")


if __name__ == "__main__":
    unittest.main()
