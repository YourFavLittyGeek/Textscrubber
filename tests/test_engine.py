"""Regression tests for the Accio engine.  Run:  python -m unittest discover tests"""
import unittest
from pathlib import Path

from accio.engine import Profile, analyze, term_to_regex

PROFILE = Profile.load(Path(__file__).resolve().parent.parent / "profiles" / "Inflammatory CAA.json")


def status(text, term):
    r = analyze(text, PROFILE)
    for h in r.hits:
        if h.term.lower() == term.lower():
            return h.status
    return None


class Context(unittest.TestCase):
    def test_simple_negation(self):
        self.assertEqual(status("FINDINGS: No microbleeds.", "microbleeds"), "negated")

    def test_list_negation(self):
        self.assertEqual(status("FINDINGS: No infarct, hemorrhage, mass effect, or microhemorrhages.",
                                "microhemorrhages"), "negated")

    def test_scope_break(self):
        self.assertEqual(status("No acute infarct; there are lobar microbleeds.", "microbleeds"), "affirmed")

    def test_post_negation(self):
        self.assertEqual(status("Microbleeds are not seen.", "Microbleeds"), "negated")
        self.assertEqual(status("FINDINGS: Microbleeds: negative.", "Microbleeds"), "negated")

    def test_pseudo_negation(self):
        self.assertNotEqual(status("No change in the vasogenic edema.", "vasogenic edema"), "negated")
        self.assertEqual(status("There is not only vasogenic edema but also microbleeds.", "vasogenic edema"),
                         "affirmed")

    def test_cannot_exclude_is_uncertain(self):
        self.assertEqual(status("CAA-related inflammation cannot be excluded.", "CAA-related inflammation"),
                         "uncertain")

    def test_probable_is_graded(self):
        self.assertEqual(status("Findings likely represent CAA-related inflammation.", "CAA-related inflammation"),
                         "probable")

    def test_family_history(self):
        self.assertEqual(status("Father had cerebral amyloid angiopathy.", "cerebral amyloid angiopathy"),
                         "family / other person")

    def test_history_section(self):
        self.assertEqual(status("CLINICAL HISTORY: Rule out amyloid angiopathy.\nFINDINGS: Normal.",
                                "amyloid angiopathy"), "negated")

    def test_header_without_colon(self):
        r = analyze("IMPRESSION\nCAA-related inflammation.", PROFILE)
        self.assertEqual(r.hits[0].section, "impression")


class Matching(unittest.TestCase):
    def test_wildcard(self):
        self.assertTrue(term_to_regex("microbleed*").search("multiple microbleeds"))

    def test_acronym_case_sensitive(self):
        self.assertIsNone(term_to_regex("CAA").search("caa"))
        self.assertIsNone(term_to_regex("cSS").search("no css changes"))
        self.assertTrue(term_to_regex("cSS").search("focal cSS over the convexity"))

    def test_nested_term_not_double_counted(self):
        r = analyze("IMPRESSION: CAA-related inflammation.", PROFILE)
        scored = [h for h in r.hits if not h.nested_in]
        self.assertEqual(len(scored), 1)
        nested = [h for h in r.hits if h.nested_in]          # kept as visible evidence, 0 points
        self.assertTrue(all(h.contribution == 0 for h in nested))
        self.assertEqual(set(r.found), {scored[0].concept})


class Classification(unittest.TestCase):
    def test_full_positive(self):
        t = ("FINDINGS: Asymmetric white matter hyperintensity with vasogenic edema. Lobar microhemorrhages.\n"
             "IMPRESSION: CAA-related inflammation.")
        self.assertEqual(analyze(t, PROFILE).classification, "Likely")

    def test_hedged_only_is_possible(self):
        t = "IMPRESSION: Possible inflammatory CAA cannot be excluded."
        self.assertEqual(analyze(t, PROFILE).classification, "Possible")

    def test_negative_report(self):
        t = "FINDINGS: No microhemorrhages or superficial siderosis.\nIMPRESSION: Normal MRI."
        self.assertEqual(analyze(t, PROFILE).classification, "Unlikely")

    def test_empty(self):
        self.assertEqual(analyze("", PROFILE).classification, "Unlikely")


class V13(unittest.TestCase):
    def test_fuzzy_typo(self):
        hits = analyze("IMPRESSION: Lobar microhemmorhages.", PROFILE).hits
        self.assertTrue(any(h.fuzzy for h in hits))

    def test_fuzzy_no_false_positive(self):
        self.assertEqual(analyze("Seen by the microbiologist.", PROFILE).hits, [])

    def test_temporal_change(self):
        hits = analyze("FINDINGS: Increased vasogenic edema.", PROFILE).hits
        self.assertTrue(any(h.change == "increased" for h in hits))

    def test_project_roundtrip(self):
        import tempfile, os
        from accio.project import save_project, load_project
        r = [analyze("Lobar microhemorrhages and vasogenic edema.", PROFILE, "x")]
        p = os.path.join(tempfile.mkdtemp(), "t.accio")
        save_project(p, r, PROFILE)
        back = load_project(p)["results"][0]
        self.assertEqual((back.score, len(back.hits)), (r[0].score, len(r[0].hits)))

    def test_learn_weights(self):
        from accio.research import learn_weights
        pos = "IMPRESSION: Vasogenic edema with lobar microhemorrhages."
        neg = "IMPRESSION: Lobar microhemorrhages only."
        res = [analyze(pos if i % 2 else neg, PROFILE, f"R{i}", meta={"MRN": f"R{i}"}) for i in range(20)]
        labels = {f"R{i}": bool(i % 2) for i in range(20)}
        d, summary = learn_weights(res, labels, "MRN", PROFILE)
        self.assertEqual(summary["n"], 20)
        self.assertTrue(d["name"].endswith("(learned)"))



if __name__ == "__main__":
    unittest.main()
