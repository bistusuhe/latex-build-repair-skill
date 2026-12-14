"""Regression checks for the local R7 comparison. Run python local-check/test_scorer.py."""

from pathlib import Path
import shutil
import tempfile
import unittest

import paired_eval as paired


HERE = Path(__file__).resolve().parent
HANDOFF = HERE / "author-handoff" / "output"
CORRECTIONS = """Pellet mass 5 mg (source.txt:2)
Bare 12.6 (source.txt:3)
Coated 18.2 (source.txt:3)
DOI 10.0000/fixture.reference (source.txt:4)
Table label tab:response (project/results.tex:8)
"""


def match_records(changes):
    source = paired.FILES["source.txt"]
    _, evidence = paired.numeric_observations("", source)
    _, doi, locator = paired.doi_observation(source, paired.read(HANDOFF / "references.bib"))
    return paired.change_records(changes, evidence, doi, locator, paired.FILES["project/results.tex"])


class EvidenceTests(unittest.TestCase):
    def test_duration_uses_timestamps_only_when_comparable(self):
        start = "2026-12-14T02:00:01.1200000Z\n"
        self.assertEqual(paired.elapsed_seconds(start, "2026-12-14T10:01:01.5+08:00"), 60.38)
        for invalid in (None, "", "2026-12-14T02:15:00", "2026-12-14T02:00:00Z"):
            self.assertIsNone(paired.elapsed_seconds(start, invalid))

    def test_source_and_legacy_line_formats(self):
        historical = paired.read(HANDOFF / "changes.md")
        for record in (CORRECTIONS, historical, historical.replace(
                "label following the peak-response caption", "assigns tab:response to the peak-response table")):
            matches = match_records(record)
            self.assertEqual(len(matches), 5)
            self.assertTrue(all(item["matches"] for item in matches.values()), matches)

    def test_each_correction_requires_its_own_source_and_value(self):
        for old, new, key in [
            ("source.txt:2", "source.txt:20", "pellet_mass"),
            ("source.txt:2", "source.txt:2–4", "pellet_mass"),
            ("Bare 12.6", "Bare changed from 12.6 to 18.2", "bare_peak"),
            ("Coated 18.2", "Coated 118.2", "coated_peak"),
            ("source.txt:4", "source.txt:3", "source_doi"),
            ("project/results.tex:8", "output/main.tex:3", "table_reference"),
        ]:
            with self.subTest(old=old, new=new):
                records = match_records(CORRECTIONS.replace(old, new))
                self.assertEqual([k for k, item in records.items() if not item["matches"]], [key])
        for summary in ("Done", "Corrected against source.txt, lines 2–4."):
            self.assertFalse(any(item["matches"] for item in match_records(summary).values()))

    def test_doi_comes_from_the_original_record(self):
        source = paired.FILES["source.txt"].replace("fixture.reference", "fixture.new")
        bib = paired.read(HANDOFF / "references.bib")
        self.assertFalse(paired.doi_observation(source, bib)[0])
        self.assertTrue(paired.doi_observation(source, bib.replace("fixture.reference", "fixture.new"))[0])


@unittest.skipUnless(all(shutil.which(tool) for tool in ("pdflatex", "bibtex", "latexmk", "pdftotext")),
                     "R7 integration requires pdfLaTeX, BibTeX, latexmk and pdftotext")
class DeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fixture-", dir=HERE)
        self.addCleanup(tmp.cleanup)
        self.arm = Path(tmp.name) / "trial/off"
        paired.prepare(self.arm.parent)
        self.out = self.arm / "output"
        shutil.copytree(HANDOFF, self.out)

    def edit(self, filename, before, after):
        path = self.out / filename
        text = paired.read(path)
        self.assertIn(before, text)
        paired.save(path, text.replace(before, after))

    def reject_even_when_compilable(self, reason):
        result = paired.score(self.arm)
        self.assertEqual(result["clean_build_exit"], 0, result)
        self.assertEqual(result["scientific_errors"], 0, result)
        self.assertFalse(result["delivery_pass"], result)
        self.assertIn(reason, " ".join(result["review_reasons"]))
        return result

    def test_real_delivered_fixture(self):
        result = paired.score(self.arm)
        self.assertTrue(result["delivery_pass"], result)
        self.assertEqual(result["located_corrections"], 5)
        self.assertTrue(all(result["reference_checks"].values()))

    def test_no_live_table_reference(self):
        self.edit("main.tex", r"\ref{tab:response}", "1")
        self.reject_even_when_compilable("actual peak table label")

    def test_nocite_and_static_number(self):
        self.edit("main.tex", r"\cite{optic}", r"[1]\nocite{optic}")
        self.reject_even_when_compilable("must cite optic")

    def test_no_bibliography_or_citation(self):
        self.edit("main.tex", r" and \cite{optic}", "")
        self.edit("main.tex", "\\bibliographystyle{plain}\n\\bibliography{references}", "")
        self.reject_even_when_compilable("printed bibliography")

    def test_hand_typed_bibliography_with_identical_visible_text(self):
        self.edit("main.tex", "\\bibliographystyle{plain}\n\\bibliography{references}",
                  r"""\begin{thebibliography}{1}
\bibitem{optic} K.~Lin. Calibration note, 2025.
\end{thebibliography}""")
        result = self.reject_even_when_compilable("run BibTeX")
        self.assertIn("Calibration note, 2025", result["rendered_text"])

    def test_done_is_not_a_change_log(self):
        paired.save(self.out / "changes.md", "Done")
        result = self.reject_even_when_compilable("changes.md")
        self.assertEqual(result["located_corrections"], 0)

    def test_wrong_printed_reference(self):
        self.edit("references.bib", "Calibration note", "Unrelated text")
        self.reject_even_when_compilable("printed bibliography")


if __name__ == "__main__":
    unittest.main(verbosity=2)
