"""Delivery contract and final build checks on isolated synthetic projects."""

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "submission" / "scripts"


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(dir=HERE, prefix="delivery-")
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.out = self.work / "output"
        self.out.mkdir()

    def write(self, name, contents):
        path = self.out / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(contents if isinstance(contents, bytes) else contents.encode("utf-8"))
        return path

    def report(self, entry, *inputs, pdf=None):
        paths = [entry, *inputs]
        report = {"status": "verified", "cwd": str(self.out), "entry": entry,
                  "project_inputs": paths,
                  "project_input_sha256": {
                      p: hashlib.sha256((self.out / p).read_bytes()).hexdigest() for p in paths}}
        if pdf is not None:
            report["pdf_sha256"] = hashlib.sha256(pdf).hexdigest()
        path = self.work / (Path(entry).stem + ".json")
        path.write_text(json.dumps(report), encoding="utf-8")
        return path

    def check(self, expected, result, *reports, schema=None, extra=()):
        case = {"case_id": 1, "output_contract": schema or {"type": "object"}}
        (self.work / "case.json").write_text(json.dumps(case), encoding="utf-8")
        self.write("result.json", json.dumps({"case_id": 1, **result}))
        command = [sys.executable, SCRIPTS / "check_result.py", "case.json", "output/result.json", *extra]
        for path in reports:
            command.extend(["--build-report", path])
        run = subprocess.run(command, cwd=self.work, text=True, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, expected, run.stderr or run.stdout)
        return json.loads(run.stdout)

    def test_entry_fragment_and_unbuilt_document(self):
        self.write("wrapper.tex", r"\input{part}")
        self.write("part.tex", "Body text")
        self.write("other.tex", r"\UnknownCommand")
        report = self.report("wrapper.tex", "part.tex")
        self.check(0, {"main_tex": "wrapper.tex", "artifacts": [{"path": "part.tex"}]}, report)
        self.check(0, {"artifact": "part.tex"}, report)
        for field in ("main_tex", "entry_tex", "main_file"):
            with self.subTest(field=field):
                self.check(1, {field: "part.tex"}, report)
        self.check(1, {"artifacts": [{"path": "other.tex"}]}, report)
        self.check(1, {}, report, extra=("--file", "other.tex"))

    def test_pdf_header_and_digest(self):
        self.write("paper.tex", "Text")
        content = b"%PDF-1.5\nfixture\n%%EOF"
        result = {"main_tex": "paper.tex", "pdf_path": "renamed.pdf"}
        self.write("renamed.pdf", content)
        self.check(1, result, self.report("paper.tex"))
        report = self.report("paper.tex", pdf=content)
        self.check(0, result, report)
        self.write("renamed.pdf", content.replace(b"fixture", b"previous"))
        self.check(1, result, report)
        self.write("renamed.pdf", "Plain text")
        self.check(1, result)
        self.check(1, {"artifacts": ["renamed.pdf"]})

    def test_multiple_reports_preserve_source_pdf_pairs(self):
        items, reports = [], []
        for name in ("first", "second"):
            self.write(name + ".tex", name)
            pdf = b"%PDF-1.5\n" + name.encode() + b"\n%%EOF"
            self.write(name + "-copy.pdf", pdf)
            items.append({"main_tex": name + ".tex", "pdf_path": name + "-copy.pdf"})
            reports.append(self.report(name + ".tex", pdf=pdf))
        self.check(0, {"artifacts": items}, *reversed(reports))
        items[0]["pdf_path"] = items[1]["pdf_path"]
        self.check(1, {"artifacts": items}, *reports)
        self.check(1, items[0], *reports)

    def test_generic_pdf_output_figure_and_preview(self):
        self.write("paper.tex", "Text")
        figure, pdf = b"%PDF-1.4\nfigure\n%%EOF", b"%PDF-1.4\npaper\n%%EOF"
        self.write("fig/paper.pdf", figure)
        self.write("preview.pdf", figure)
        report = self.report("paper.tex", "fig/paper.pdf", pdf=pdf)
        result = {"files": ["fig/paper.pdf", "preview.pdf", "paper.pdf"]}
        self.write("paper.pdf", pdf)
        self.check(0, result, report)
        self.write("paper.pdf", figure)
        self.check(1, result, report)

    def test_literal_examples_preserve_real_dependency_locations(self):
        example = (r"\verb|\input{no}| and \verb*+\include{no}+" "\n"
                   r"\begin{verbatim}" "\n" r"\bibliography{no}" "\n" r"\end{verbatim}" "\n"
                   r"% \input{no}" "\n" r"\verb%\input{no}% \input{real}")
        self.write("paper.tex", example)
        failure = self.check(1, {"main_tex": "paper.tex"})
        self.assertEqual(len(failure["errors"]), 1)
        self.assertIn("paper.tex:6:", failure["errors"][0])
        self.write("real.tex", "Body")
        self.check(0, {"main_tex": "paper.tex"})

    def test_dynamic_artifacts_and_nullable_partial_result(self):
        nullable = {"type": ["string", "null"]}
        schema = {"type": "object", "required": ["pdf_path"], "properties": {
            "pdf_path": nullable, "translations": {"type": "object",
                "additionalProperties": {**nullable, "x-artifact": True}}}}
        result = {"status": "partial", "pdf_path": None, "translations": {"fi": None, "fr": "fr.tex"}}
        missing = self.check(1, result, schema=schema)
        self.assertEqual(len(missing["errors"]), 1)
        self.assertIn("/translations/fr", missing["errors"][0])
        self.write("fr.tex", "Texte")
        self.assertEqual(self.check(0, result, schema=schema)["checked_files"], ["fr.tex"])
        self.check(1, result, schema=schema, extra=("--artifact", "/pdf_path"))
        self.check(1, result)

    @unittest.skipUnless(shutil.which("latexmk") and shutil.which("pdflatex"), "requires latexmk and pdflatex")
    def test_real_build_and_swapped_delivery(self):
        self.write("paper.tex", r"""\documentclass{article}
\begin{document}
\verb|\input{illustration}|
\input{section}
\end{document}
""")
        self.write("section.tex", "Body text")
        build = subprocess.run([sys.executable, SCRIPTS / "verify_build.py", "paper.tex",
                                "--engine", "pdflatex", "--build-dir", "build"],
                               cwd=self.out, capture_output=True, timeout=150)
        report = self.out / "build" / "verification.json"
        self.assertEqual(build.returncode, 0, report.read_text(encoding="utf-8") if report.exists() else build.stderr)
        shutil.copyfile(self.out / "build" / "paper.pdf", self.out / "delivered.pdf")
        result = {"main_tex": "paper.tex", "pdf_path": "delivered.pdf", "files": ["section.tex"]}
        self.check(0, result, report)
        self.check(1, {**result, "main_tex": "section.tex"}, report)
        self.write("delivered.pdf", b"%PDF-1.5\nstale\n%%EOF")
        self.check(1, result, report)


if __name__ == "__main__":
    unittest.main(verbosity=2)
