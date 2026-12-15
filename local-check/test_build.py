"""Negative controls and real clean builds for manuscript verification."""

import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "submission/scripts/verify_build.py"
VERIFY = runpy.run_path(str(SCRIPT))


class BuildTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=HERE, prefix="build-check-")
        self.addCleanup(work.cleanup)
        self.project = Path(work.name) / "out"
        self.project.mkdir()

    def build(self, name, *options, engine="pdflatex"):
        for tool in ("latexmk", engine, "pdftotext"):
            if not shutil.which(tool):
                self.skipTest(f"{tool} unavailable")
        result = subprocess.run([sys.executable, SCRIPT, "main.tex", "--engine", engine,
                                 "--build-dir", name, *options], cwd=self.project,
                                capture_output=True, timeout=150, encoding="utf-8", errors="replace")
        location = self.project / name / "verification.json"
        self.assertTrue(location.is_file(), result.stderr)
        report = json.loads(location.read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, {"verified": 0, "needs_review": 2, "failed": 1}[report["status"]])
        return report

    def source(self, text, preamble=""):
        (self.project / "main.tex").write_text(
            "\\documentclass{article}\n" + preamble + "\n\\begin{document}\n" + text + "\n\\end{document}\n",
            encoding="utf-8")

    def test_missing_chapter_logged_by_package_and_then_restored(self):
        (self.project / "loadchapter.sty").write_text(
            "\\newcommand{\\loadresults}{\\include{results}}\n", encoding="utf-8")
        self.source(r"Introduction.\loadresults", r"\usepackage{loadchapter}")
        report = self.build("missing")
        self.assertEqual(report["return_code"], 0)
        self.assertEqual(report["status"], "needs_review", report)
        finding = next(d for d in report["diagnostics"] if d["category"] == "missing_source")
        lines = (self.project / "missing" / finding["log_file"]).read_text(encoding="utf-8").splitlines()
        self.assertIn("results.tex", lines[finding["log_line"] - 1])
        self.assertEqual(report["first_error_candidate"]["kind"], "missing_file")
        (self.project / "results.tex").write_text("Complete results.\n", encoding="utf-8")
        report = self.build("restored", "--expect-text", "Complete results.")
        self.assertEqual(report["status"], "verified", report)
        self.assertIn("results.tex", report["project_input_sha256"])

    def test_source_diagnostics_disregard_normal_first_run_files(self):
        diagnostics = VERIFY["diagnostics"]
        lines = "No file main.aux.\nNo file main.toc.\nNo file main.bbl.\nNo file paper.tex.\n"
        self.assertEqual([f["category"] for f in diagnostics(lines)], ["missing_source"])

    def test_local_style_must_travel_with_the_source(self):
        support = self.project.parent / "support"
        support.mkdir()
        style = support / "reviewfixture.sty"
        style.write_text("\\newcommand{\\reviewtext}{Hello.}\n", encoding="utf-8")
        self.source(r"\reviewtext", r"\usepackage{../support/reviewfixture}")
        report = self.build("outside")
        self.assertEqual(report["return_code"], 0)
        self.assertEqual(report["status"], "needs_review", report)
        self.assertTrue(any(path.endswith("support/reviewfixture.sty") for path in report["external_inputs"]))
        self.assertTrue(any(d["category"] == "external_input" for d in report["diagnostics"]))
        shutil.copyfile(style, self.project / style.name)
        self.source(r"\reviewtext", r"\usepackage{reviewfixture}")
        report = self.build("inside")
        self.assertEqual(report["status"], "verified", report)
        self.assertEqual(report["external_inputs"], [])
        self.assertIn(style.name, report["project_input_sha256"])

    def test_text_does_not_accept_part_of_a_decimal_or_label(self):
        self.source("Sample mass 0.5 mg. See Table 1.1. Value 42.6.")
        bad = ["5 mg", "See Table 1.", "Table 1", "Value 42", "2.6"]
        good = ["0.5 mg", "See Table 1.1.", "Table 1.1", "42.6"]
        report = self.build("numbers", *(arg for phrase in bad + good for arg in ("--expect-text", phrase)))
        self.assertEqual(report["status"], "needs_review", report)
        self.assertEqual([c["expected"] for c in report["manuscript_checks"] if c["status"] == "mismatch"], bad)
        self.assertEqual([c["expected"] for c in report["manuscript_checks"] if c["status"] == "passed"], good)

    def test_bilingual_pdf(self):
        for package in ("ctexart.cls", "FandolSong-Regular.otf"):
            if not shutil.which("kpsewhich") or subprocess.run(
                    ["kpsewhich", package], capture_output=True, timeout=15).returncode:
                self.skipTest(f"{package} unavailable")
        (self.project / "main.tex").write_text(
            "\\documentclass[fontset=fandol]{ctexart}\n\\begin{document}\n"
            "样本质量为 5 mg。Sample mass 5 mg.\n\\end{document}\n", encoding="utf-8")
        report = self.build("bilingual", "--expect-text", "样本质量", "--expect-text", "Sample mass 5 mg.",
                            engine="xelatex")
        self.assertEqual(report["status"], "verified", report)

    def test_active_subset_is_not_a_verified_full_manuscript(self):
        for name, text in [("intro", "Study design."), ("results", "Result marker 413.")]:
            (self.project / (name + ".tex")).write_text(text, encoding="utf-8")
        body = r"\include{intro}\include{results}"
        self.source(body, r"\includeonly{intro}")
        full = self.build("subset")
        self.assertEqual(full["status"], "needs_review", full)
        self.assertIn("results.aux", full["omitted_includes"][0]["message"])
        self.assertIn("omitted_include", {d["category"] for d in full["diagnostics"]})
        partial = self.build("extract", "--partial", "--expect-text", "Study design.")
        self.assertEqual((partial["status"], partial["scope"]), ("verified", "partial"), partial)
        self.assertIn("--partial", partial["rebuild_arguments"])
        self.assertTrue(partial["omitted_includes"])
        self.source(body, r"\includeonly{intro,results}")
        complete = self.build("complete", "--expect-text", "Result marker 413.")
        self.assertEqual(complete["status"], "verified", complete)
        self.assertEqual(complete["omitted_includes"], [])

    def test_reference_requires_key_at_use_site_and_printed_sentence(self):
        body = r"""% Accuracy is shown in Table~\ref{tab:accuracy}.
\verb|Accuracy is shown in Table~\ref{tab:accuracy}.|

Accuracy is shown in
Table~\ref{tab:latency}.
\begin{table}[ht]\caption{Accuracy}\label{tab:accuracy}93 percent\end{table}
\begin{table}[ht]\caption{Latency}\label{tab:latency}8 ms\end{table}"""
        flags = ("--expect-label", "tab:accuracy", "1", "--expect-ref", "tab:accuracy",
                 "Accuracy is shown in Table {ref}.")
        self.source(body)
        bad = self.build("wrong", *flags)
        self.assertEqual(bad["status"], "needs_review", bad)
        self.assertEqual({c["kind"] for c in bad["manuscript_checks"] if c["status"] == "mismatch"},
                         {"reference_site", "pdf_text"})
        self.source(body.replace(r"\ref{tab:latency}", r"\ref{tab:accuracy}"))
        good = self.build("right", *flags)
        self.assertEqual(good["status"], "verified", good)
        self.assertIn("--expect-ref", good["rebuild_arguments"])
        self.assertEqual(good["manuscript_checks"][1]["location"], [{"file": "main.tex", "line": 7}])
        self.assertTrue(good["manuscript_checks"][2]["pdf_pages"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
