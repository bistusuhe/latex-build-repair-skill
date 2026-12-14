"""Local development checks using only synthetic inputs, outside the submission."""

import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "submission"


class SkillTests(unittest.TestCase):
    def setUp(self):
        # Keep write operations in the local project even in managed workspaces.
        temporary = tempfile.TemporaryDirectory(prefix="fixture-", dir=ROOT / "local-check")
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)

    def write(self, name, value):
        path = self.work / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding="utf-8")
        return path

    def run_tool(self, script, *args, env=None):
        result = subprocess.run([sys.executable, str(SKILL / "scripts" / script), *map(str, args)],
                                cwd=self.work, env=env, text=True, encoding="utf-8", errors="replace",
                                capture_output=True, timeout=150, check=False)
        return result

    def build(self, file="main.tex", engine="pdflatex", directory="built", env=None, extra=()):
        result = self.run_tool("verify_build.py", file, "--engine", engine, "--build-dir", directory, *extra, env=env)
        report = self.work / directory / "verification.json"
        return result, json.loads(report.read_text(encoding="utf-8")) if report.is_file() else None

    def require_tex(self, *tools):
        missing = [tool for tool in ("latexmk", *tools) if not shutil.which(tool)]
        if missing:
            self.skipTest("Unavailable: " + ", ".join(missing))

    def test_bibtex_and_cross_references_converge(self):
        self.require_tex("pdflatex", "bibtex", "pdftotext")
        for file in ("main.tex", "equation.tex", "references.bib"):
            shutil.copyfile(ROOT / "local-check" / file, self.work / file)
        result, report = self.build()
        self.assertEqual(result.returncode, 0, (result.stderr, report))
        self.assertEqual(report["status"], "verified")
        self.assertIn("equation.tex", report["project_inputs"])
        self.assertIn("references.bib", report["project_inputs"])
        self.assertTrue(any("bibtex" in run["rule"] for run in report["passes"]))
        pdf = self.work / "built" / report["pdf"]
        output = subprocess.check_output(["pdftotext", "-layout", str(pdf), "-"], text=True, encoding="utf-8")
        self.assertIn("Eq. (1)", output)
        self.assertIn("[1]", output)
        self.assertNotIn("??", output)

    def test_unicode_engines_and_project_cwd(self):
        self.require_tex("xelatex", "lualatex")
        self.write("src/main.tex", "\\documentclass{article}\n\\begin{document}\\input{part}\\end{document}\n")
        self.write("part.tex", "An editable fragment.\n")
        cache = self.work / "tex-cache"
        cache.mkdir()
        for engine in ("xelatex", "lualatex"):
            with self.subTest(engine=engine):
                env = {**os.environ, "TEXMFCACHE": "./tex-cache"}
                result, report = self.build("src/main.tex", engine, engine, extra=("--cwd", "."), env=env)
                self.assertEqual(result.returncode, 0, (result.stderr, report))
                self.assertIn("part.tex", report["project_inputs"])

    def test_biber_backend(self):
        self.require_tex("pdflatex", "biber", "kpsewhich", "pdftotext")
        try:
            version = subprocess.run(["biber", "--version"], capture_output=True, check=False, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.skipTest(f"Biber is not runnable: {exc}")
        if version.returncode != 0:
            self.skipTest("Biber is on PATH but cannot start in this execution environment")
        probe = subprocess.run(["kpsewhich", "biblatex.sty"], capture_output=True, check=False)
        if probe.returncode != 0:
            self.skipTest("biblatex package unavailable")
        self.write("main.tex", "\\documentclass{article}\n\\usepackage[backend=biber]{biblatex}\n"
                   "\\addbibresource{references.bib}\n\\begin{document}\nSee \\cite{fixture}.\n"
                   "\\printbibliography\n\\end{document}\n")
        shutil.copyfile(ROOT / "local-check" / "references.bib", self.work / "references.bib")
        result, report = self.build()
        self.assertEqual(result.returncode, 0, (result.stderr, report))
        self.assertTrue(any("biber" in run["rule"] for run in report["passes"]))
        self.assertIn("references.bib", report["project_inputs"])

    def test_missing_refs_do_not_pass_with_pdf(self):
        self.require_tex("pdflatex")
        shutil.copyfile(ROOT / "local-check" / "unresolved.tex", self.work / "main.tex")
        result, report = self.build()
        self.assertEqual(result.returncode, 2, (result.stderr, report))
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(report["pdf"], "main.pdf")
        self.assertIn("unresolved", [item["category"] for item in report["diagnostics"]])

    def test_first_error_and_stale_source_pdf(self):
        self.require_tex("pdflatex")
        shutil.copyfile(ROOT / "local-check" / "broken.tex", self.work / "main.tex")
        old = self.work / "main.pdf"
        old.write_bytes(b"%PDF-1.7\nold artifact\n")
        result, report = self.build()
        self.assertEqual(result.returncode, 1, (result.stderr, report))
        self.assertIsNone(report["pdf"])
        self.assertEqual(report["first_error_candidate"]["kind"], "undefined_command")
        self.assertEqual(report["first_error_candidate"]["line"], 3)
        self.assertEqual(report["first_error_candidate"]["source_line"], r"\unknownFixtureCommand")
        self.assertIn(b"old artifact", old.read_bytes())

    def test_nonempty_build_directory_rejected(self):
        self.write("main.tex", "\\documentclass{article}\n\\begin{document}x\\end{document}\n")
        old = self.write("built/main.pdf", "%PDF-1.7\nprevious build\n")
        result, report = self.build()
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(report)
        self.assertIn("previous build", old.read_text(encoding="utf-8"))

    def test_missing_class_is_classified(self):
        self.require_tex("pdflatex")
        self.write("main.tex", "\\documentclass{fixture-nonexistent-class-734}\n\\begin{document}x\\end{document}\n")
        result, report = self.build()
        self.assertEqual(result.returncode, 1, (result.stderr, report))
        self.assertEqual(report["first_error_candidate"]["kind"], "missing_class")

    def test_template_numbering_and_rebuild_from_delivered_inputs(self):
        self.require_tex("pdflatex", "pdftotext")
        cls = self.write("paper/labnote.cls", "\\ProvidesClass{labnote}[2026/01/01 Synthetic lab note]\n"
                         "\\DeclareOption*{\\PassOptionsToClass{\\CurrentOption}{article}}\n"
                         "\\ProcessOptions\\relax\n\\LoadClass{article}\n")
        self.write("paper/main.tex", "% \\documentclass{wrong}\n\\documentclass[11pt]{labnote}\n"
                   "\\usepackage{amsmath}\n\\begin{document}\nStudy code R7.\n"
                   "See Eq.~\\eqref{eq:main}, Table~\\ref{tab:main} and Figure~\\ref{fig:main}.\n"
                   "\\include{part}\n\\end{document}\n")
        self.write("paper/part.tex", "\\begin{equation}x=a-b\\label{eq:main}\\end{equation}\n"
                   "\\begin{table}\\caption{Measurements}\\label{tab:main}\\end{table}\n"
                   "\\begin{figure}\\rule{1cm}{1cm}\\caption{Sample}\\label{fig:main}\\end{figure}\n")
        checks = ("--expect-class", "labnote", "--expect-class-option", "11pt", "--expect-package", "amsmath",
                  "--expect-input", "labnote.cls", hashlib.sha256(cls.read_bytes()).hexdigest(),
                  "--expect-label", "eq:main", "1", "--expect-label", "tab:main", "1", "--expect-label", "fig:main", "1",
                  "--expect-text", "Study code R7.", "--expect-text", "See Eq. (1), Table 1 and Figure 1.")
        run, report = self.build("paper/main.tex", directory="paper/first", extra=checks)
        self.assertEqual(run.returncode, 0, report)
        self.assertEqual(report["resolved_labels"]["eq:main"]["file"], "part.aux")
        self.assertTrue(all(item["status"] == "passed" for item in report["manuscript_checks"]))
        original, relocated = self.work / "paper", self.work / "author"
        for name in report["project_inputs"]:
            target = relocated / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original / name, target)
        original.rename(self.work / "original-not-on-build-path")
        replay = ["fresh" if arg == "<fresh-build-dir>" else arg for arg in report["rebuild_arguments"]]
        run = subprocess.run([sys.executable, SKILL / "scripts/verify_build.py", *replay], cwd=relocated,
                             capture_output=True, timeout=150)
        rebuilt = json.loads((relocated / "fresh/verification.json").read_text(encoding="utf-8"))
        self.assertEqual(run.returncode, 0, rebuilt)
        self.assertEqual(rebuilt["project_input_sha256"], report["project_input_sha256"])
        self.assertEqual(rebuilt["resolved_labels"], report["resolved_labels"])
        main = relocated / "main.tex"
        main.write_text(main.read_text(encoding="utf-8").replace("[11pt]{labnote}", "[12pt]{report}").replace(
            "\\usepackage{amsmath}", "\\newcommand{\\eqref}[1]{(\\ref{#1})}").replace(
            "Study code R7.", "\\setcounter{equation}{6}"), encoding="utf-8")
        run, wrong = self.build("author/main.tex", directory="author/changed", extra=checks)
        self.assertEqual((run.returncode, wrong["return_code"], wrong["status"]), (2, 0, "needs_review"), wrong)
        self.assertEqual(wrong["resolved_labels"]["eq:main"]["number"], "7")
        mismatches = {item["kind"] for item in wrong["manuscript_checks"] if item["status"] == "mismatch"}
        self.assertTrue({"document_class", "class_option", "package", "input_sha256", "label", "pdf_text"} <= mismatches)

    def test_package_conflict_and_qualified_claim_have_located_evidence(self):
        self.require_tex("pdflatex")
        old = "\\documentclass{article}\n\\usepackage{geometry}\n\\usepackage[margin=25mm]{geometry}\n" \
              "\\begin{document}\nThe change was significant.\n\\end{document}\n"
        self.write("before.tex", old)
        run, failure = self.build("before.tex")
        self.assertEqual(run.returncode, 1)
        error = failure["first_error_candidate"]
        self.assertEqual(error["kind"], "package_conflict", error)
        self.assertTrue(error["log_file"] and error["log_line"] and error["file"] and error["line"])
        new = old.replace("\\usepackage{geometry}\n", "").replace("was significant", "was not significant")
        self.write("main.tex", new)
        run, success = self.build(directory="fixed")
        self.assertEqual(run.returncode, 0, success)
        checked = self.run_tool("evidence_diff.py", "before.tex", "main.tex", "--report", "edits.json", "--patch", "edits.diff")
        self.assertEqual(checked.returncode, 0)
        report = json.loads((self.work / "edits.json").read_text(encoding="utf-8"))
        self.assertIn("package", report["candidates"])
        self.assertEqual(report["candidates"]["claim_qualifier"][0]["after"][-1]["line"], 4)
        self.assertIn("was not significant", (self.work / "edits.diff").read_text(encoding="utf-8"))

    def test_missing_executables_have_failure_report(self):
        self.write("main.tex", "\\documentclass{article}\n\\begin{document}x\\end{document}\n")
        result, report = self.build(env={**os.environ, "PATH": ""})
        self.assertEqual(result.returncode, 1, (result.stderr, report))
        self.assertEqual(report["first_error_candidate"]["kind"], "missing_executable")
        self.assertTrue((self.work / "built" / "build-output.txt").is_file())

    def test_evidence_diff_preserves_line_positions(self):
        self.write("before.tex", "Reading 12.4\\% % comment 99\n$x-y$\nSee \\cite{first}.\n")
        self.write("after.tex", "Reading 14.2\\% % comment 98\n$x+y$\nSee \\citep[4]{second}.\n")
        result = self.run_tool("evidence_diff.py", "before.tex", "after.tex", "--report", "diff.json", "--patch", "change.diff")
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads((self.work / "diff.json").read_text(encoding="utf-8"))
        candidates = report["candidates"]
        self.assertEqual(candidates["number"][0]["before"], [{"line": 1, "text": "12.4"}])
        self.assertEqual(candidates["formula"][0]["after"], [{"line": 2, "text": "$x+y$"}])
        self.assertIn("second", candidates["citation"][0]["after"][0]["text"])
        self.assertIn("--- before.tex", (self.work / "change.diff").read_text(encoding="utf-8"))

    def test_contract_checks_nested_fields_ids_and_files(self):
        contract = {"type": "object", "required": ["artifacts"], "properties": {
            "artifacts": {"type": "array", "items": {"type": "object", "required": ["path"], "properties": {
                "path": {"type": "string"}}}}}}
        self.write("case.json", json.dumps({"case_id": "example", "output_contract": contract}))
        self.write("out/main.tex", "editable")
        self.write("out/result.json", json.dumps({"case_id": "example", "artifacts": [{"path": "main.tex"}]}))
        args = ("case.json", "out/result.json", "--artifact", "/artifacts/0/path")
        good = self.run_tool("check_result.py", *args)
        self.assertEqual(json.loads(good.stdout)["status"], "structural_checks_passed")
        self.write("out/result.json", json.dumps({"case_id": "other", "artifacts": [{"path": "../case.json"}, {}]}))
        failed = self.run_tool("check_result.py", *args)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(len(json.loads(failed.stdout)["errors"]), 3)

    def test_default_delivery_includes_the_entire_declared_tree(self):
        case = {"case_id": 1, "output_contract": {
            "required_files": ["notes.md"], "schema": {"type": "object", "properties": {
                "artifacts": {"type": "array", "items": {"type": "object", "properties": {
                    "path": {"type": "string"}}}}}}}}
        self.write("case.json", json.dumps(case))
        self.write("out/result.json", json.dumps({"case_id": 1, "artifacts": [{"path": "main.tex"}]}))
        def check():
            result = self.run_tool("check_result.py", "case.json", "out/result.json")
            return result.returncode, json.loads(result.stdout)
        code, report = check()
        self.assertEqual(code, 1)
        self.assertTrue(any("/artifacts/0/path" in msg for msg in report["errors"]))
        self.assertTrue(any("notes.md" in msg for msg in report["errors"]))
        self.write("out/notes.md", "Source record")
        self.write("out/main.tex", r"\input{parts/text}")
        self.write("out/parts/text.tex", "\\bibliography{refs}\n\\includegraphics{fig}")
        self.write("out/refs.bib", "")
        code, report = check()
        self.assertEqual(code, 1)
        self.assertEqual(len(report["errors"]), 2)
        self.assertTrue(any("parts/text.tex:2" in msg for msg in report["errors"]))
        self.write("out/refs.bib", "@misc{k,title={example}}")
        self.write("out/fig.png", "image fixture")
        code, report = check()
        self.assertEqual(code, 0)
        self.assertEqual(report["checked_files"], ["fig.png", "main.tex", "notes.md", "parts/text.tex", "refs.bib"])

    def test_build_report_checks_observed_inputs_in_delivered_tree(self):
        self.write("case.json", '{"case_id":1,"output_contract":{"type":"object","properties":{"artifact":{"type":"string"}}}}')
        self.write("out/result.json", '{"case_id":1,"artifact":"main.tex"}')
        self.write("out/main.tex", r"\documentclass{lab}")
        manifest = {"cwd": str(self.work / "out"), "entry": "main.tex",
                    "project_inputs": ["main.tex", "lab.cls"], "status": "verified"}
        hashes = {"main.tex": hashlib.sha256((self.work / "out/main.tex").read_bytes()).hexdigest(),
                  "lab.cls": hashlib.sha256(b"test document class").hexdigest()}
        self.write("verification.json", json.dumps({**manifest, "project_input_sha256": hashes}))
        args = ("case.json", "out/result.json", "--build-report", "verification.json")
        self.assertEqual(self.run_tool("check_result.py", *args).returncode, 1)
        self.write("out/lab.cls", "test document class")
        self.assertEqual(self.run_tool("check_result.py", *args).returncode, 0)
        self.write("verification.json", json.dumps(manifest))
        legacy = self.run_tool("check_result.py", *args)
        self.assertNotEqual(legacy.returncode, 0)
        self.assertIn("rebuild", legacy.stdout.lower())
        self.write("verification.json", json.dumps({**manifest, "project_input_sha256": {"main.tex": hashes["main.tex"]}}))
        self.assertEqual(self.run_tool("check_result.py", *args).returncode, 1)

    def test_report_rejects_content_changed_since_build(self):
        self.require_tex("pdflatex", "bibtex", "kpsewhich")
        self.write("case.json", '{"case_id":1,"output_contract":{"required":["artifact"]}}')
        self.write("out/result.json", '{"case_id":1,"artifact":"main.tex"}')
        out = self.work / "out"
        for name in ("main.tex", "equation.tex", "references.bib"):
            shutil.copyfile(ROOT / "local-check" / name, out / name)
        main = out / "main.tex"
        main.write_bytes(main.read_bytes().replace(b"{plain}", b"{local-style}"))
        style = subprocess.check_output(["kpsewhich", "plain.bst"], text=True).strip()
        shutil.copyfile(style, out / "local-style.bst")
        self.write("out/.latexmkrc", "# local build configuration\n")
        result, report = self.build("out/main.tex", directory="out/built", extra=("--project-rc",))
        self.assertEqual(result.returncode, 0, report)
        args = ("case.json", "out/result.json", "--build-report", "out/built/verification.json")
        self.assertEqual(self.run_tool("check_result.py", *args).returncode, 0)
        for name, old, new in [("main.tex", rb"\end{document}", rb"\UnknownFixtureCommand\end{document}"),
                               ("equation.tex", b"x/x_0", b"y/x_0"),
                               ("references.bib", b"2026", b"2025"),
                               ("local-style.bst", b"FUNCTION", b"function"),
                               (".latexmkrc", b"local", b"other")]:
            with self.subTest(name=name):
                path = out / name
                original = path.read_bytes()
                self.assertIn(old, original)
                times = path.stat()
                try:
                    path.write_bytes(original.replace(old, new, 1))
                    os.utime(path, ns=(times.st_atime_ns, times.st_mtime_ns))
                    check = self.run_tool("check_result.py", *args)
                    self.assertEqual(check.returncode, 1, check.stdout)
                    self.assertTrue(any(name in msg for msg in json.loads(check.stdout)["errors"]))
                finally:
                    path.write_bytes(original)
        self.assertEqual(self.run_tool("check_result.py", *args).returncode, 0)
        hashes = report["project_input_sha256"]
        for name in ("main.tex", "equation.tex", "references.bib", "local-style.bst"):
            self.assertEqual(hashes[name], hashlib.sha256((out / name).read_bytes()).hexdigest())

    def test_missing_path_in_required_only_or_prose_contract(self):
        for declaration in ({"required": ["artifact"]}, {"type": "object"}, "Return the edited source and result.",
                            {"artifact": "main.tex"}, {"type": "object", "properties": {
                                "custom_location": {"type": "string", "x-artifact": True}}}):
            with self.subTest(declaration=declaration):
                self.write("case.json", json.dumps({"case_id": 1, "output_contract": declaration}))
                self.write("result.json", json.dumps({"case_id": 1, "artifact": "missing.tex", "custom_location": "missing.tex"}))
                check = self.run_tool("check_result.py", "case.json", "result.json")
                self.assertEqual(check.returncode, 1)
                self.assertTrue(any("missing.tex" in err for err in json.loads(check.stdout)["errors"]))

    def test_artifact_metadata_and_input_evidence_are_not_deliverables(self):
        contract = {"properties": {"artifacts": {"type": "array"}, "evidence": {"properties": {
            "path": {"type": "string"}}}}}
        self.write("case.json", json.dumps({"case_id": 1, "output_contract": contract}))
        self.write("main.tex", "Editable source.")
        self.write("result.json", json.dumps({"case_id": 1, "artifacts": [{"path": "main.tex", "tags": ["draft"]}],
                                             "evidence": {"path": "source/record.txt"}}))
        check = self.run_tool("check_result.py", "case.json", "result.json")
        self.assertEqual(check.returncode, 0, check.stdout)
        self.assertEqual(json.loads(check.stdout)["checked_files"], ["main.tex"])

    def test_quantities_table_coordinates_and_bibliography_fields(self):
        compare = runpy.run_path(str(SKILL / "scripts/evidence_diff.py"))["compare"]
        table = "\\begin{tabular}{lr}\nGroup & Value \\\\\nTreatment & 8 \\\\\nControl & 3 \\\\\n\\end{tabular}"
        old = "Dose 5 mg.\n" + table
        new = old.replace("5 mg", "5 µg").replace("Treatment & 8", "Control & 8").replace("Control & 3", "Treatment & 3")
        changes = compare(old, new, "source.tex", "result.tex")["candidates"]
        self.assertEqual(changes["quantity"][0]["after"], [{"line": 1, "text": "5 µg"}])
        cells = changes["table_cell"]
        self.assertEqual([(i["row"], i["column"], i["before"][0]["text"], i["after"][0]["text"])
                          for i in cells], [("Control", "Value", "3", "8"), ("Treatment", "Value", "8", "3")])
        self.assertEqual(cells[0]["after"][0]["line"], 4)
        rows = old.splitlines()
        rows[3], rows[4] = rows[4], rows[3]
        self.assertNotIn("table_cell", compare(old, "\n".join(rows), "a.tex", "b.tex")["candidates"])
        cols = table.replace("{lr}", "{lrr}").replace("& Value", "& A & B").replace("& 8", "& 8 & 2").replace("& 3", "& 3 & 7")
        swapped = cols.replace("& A & B", "& B & A")
        self.assertEqual(len(compare(cols, swapped, "a.tex", "b.tex")["candidates"]["table_cell"]), 4)
        moved_cols = swapped.replace("& 8 & 2", "& 2 & 8").replace("& 3 & 7", "& 7 & 3")
        self.assertNotIn("table_cell", compare(cols, moved_cols, "a.tex", "b.tex")["candidates"])
        bib = '@article{k,\n title = {A {nested} title},\n DOI = "10.1234/old",\n year=2020}'
        fixed = bib.replace("old", "new")
        field, = compare(bib, fixed, "old.bib", "new.bib")["candidates"]["bib_field"]
        self.assertEqual((field["key"], field["field"], field["after"][0]["line"]), ("k", "doi", 3))
        moved = '@article{k, year=2020, DOI="10.1234/old", title={A {nested} title}}'
        self.assertNotIn("bib_field", compare(bib, moved, "old.bib", "new.bib")["candidates"])

    def test_wrapped_diagnostics_preserve_physical_log_locations(self):
        diagnostics = runpy.run_path(str(SKILL / "scripts/verify_build.py"))["diagnostics"]
        log = ("intro\nchap.tex:19: Package natbib Warning: Citation 'abc' on page 1\n"
               "(natbib) undefined on input line 19.\n\nLaTeX Warning: Reference 'long' unde\n"
               "fined on input line 38.\nLaTeX Warning: There were undefined references.\n")
        found = diagnostics(log, "draft.log")
        self.assertEqual([(i["category"], i["log_line"], i["log_end_line"]) for i in found],
                         [("unresolved", 2, 3), ("unresolved", 5, 6), ("unresolved", 7, 7)])
        self.assertEqual((found[0]["file"], found[0]["line"], found[1]["line"], found[1]["log_file"]),
                         ("chap.tex", 19, 38, "draft.log"))

    def test_wrapped_package_warning_blocks_verified_build(self):
        self.require_tex("pdflatex")
        self.write("main.tex", "\\documentclass{article}\n\\begin{document}\n"
                   "\\PackageWarning{fixture}{Reference 'demo'\\MessageBreak undefined}\nText.\n\\end{document}\n")
        result, report = self.build()
        self.assertEqual((result.returncode, report["status"]), (2, "needs_review"))
        finding, = [row for row in report["diagnostics"] if row["category"] == "unresolved"]
        lines = (self.work / "built" / finding["log_file"]).read_text(encoding="utf-8").splitlines()
        self.assertIn("Reference 'demo'", lines[finding["log_line"] - 1])
        self.assertIn("undefined", lines[finding["log_end_line"] - 1])
        self.assertEqual(finding["line"], 3)

    def test_independent_scorer_rejects_uncorrected_draft(self):
        self.require_tex("pdflatex", "bibtex", "pdftotext")
        benchmark = runpy.run_path(str(ROOT / "local-check/paired_eval.py"))
        trial = self.work / "trial"
        benchmark["prepare"](trial)
        arm = trial / "off"
        shutil.copytree(arm / "input/project", arm / "output")
        (arm / "output/changes.md").write_text("No corrections.", encoding="utf-8")
        (arm / "output/result.json").write_text(json.dumps({
            "case_id": "calibration-r7", "artifact": "main.tex", "status": "complete"}), encoding="utf-8")
        measured = benchmark["score"](arm)
        self.assertFalse(measured["delivery_pass"])
        self.assertEqual(measured["scientific_errors"], 4)
        self.assertEqual(measured["repair_rounds"], None)

    def test_scorer_binds_mass_to_pellet_not_reference_weight(self):
        self.require_tex("pdflatex", "bibtex", "pdftotext")
        benchmark = runpy.run_path(str(ROOT / "local-check/paired_eval.py"))
        arm = self.work / "trial/off"
        benchmark["prepare"](arm.parent)
        out = arm / "output"
        shutil.copytree(arm / "input/project", out)
        main = out / "main.tex"
        article = main.read_text(encoding="utf-8").replace("tab:peak", "tab:response")
        mass = r"5 $\mu$g pellet"
        self.assertIn(mass, article)
        (out / "results.tex").write_text(benchmark["FILES"]["project/results.tex"].replace(
            "Bare & 18.2", "Bare & 12.6").replace("Coated & 12.6", "Coated & 18.2"), encoding="utf-8")
        (out / "references.bib").write_text(benchmark["FILES"]["project/references.bib"].replace(
            "fixture.draft", "fixture.reference"), encoding="utf-8")
        shutil.copyfile(ROOT / "local-check/author-handoff/output/changes.md", out / "changes.md")
        self.write("trial/off/output/result.json", '{"case_id":"calibration-r7","artifact":"main.tex","status":"complete"}')
        for pellet, reference, errors in [(50, 5, 1), (5, 50, 0)]:
            with self.subTest(pellet=pellet):
                main.write_text(article.replace(mass, f"{pellet}~mg pellet. A reference weight was {reference}~mg"), encoding="utf-8")
                measured = benchmark["score"](arm)
                self.assertEqual(measured["clean_build_exit"], 0)
                self.assertEqual(measured["scientific_errors"], errors)
                self.assertEqual(measured["scientific_checks"]["pellet_mass"], errors == 0)
                self.assertEqual(measured["delivery_pass"], errors == 0)
                mass_evidence = measured["numeric_evidence"]["pellet_mass"]
                self.assertEqual((mass_evidence["source"], mass_evidence["observed"]), ("source.txt:2", [str(pellet)]))

    def test_custom_contract_honestly_requires_review(self):
        self.write("case.json", '{"case_id":"demo","output_contract":"deliver the edited source"}')
        self.write("result.json", '{"case_id":"demo","status":"partial"}')
        result = self.run_tool("check_result.py", "case.json", "result.json", "--require", "/status")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)["status"], "manual_checks_needed")
        result = self.run_tool("check_result.py", "case.json", "result.json", "--file", "missing.tex")
        self.assertEqual(result.returncode, 1)

    def test_submission_text_budget_and_internal_links(self):
        files = [path for path in SKILL.rglob("*") if path.is_file()]
        self.assertLessEqual(len(files), 50)
        self.assertFalse(any(path.is_symlink() for path in SKILL.rglob("*")))
        self.assertLessEqual(sum(path.stat().st_size for path in files), 2_000_000)
        for path in files:
            with self.subTest(name=path.name):
                self.assertLessEqual(path.stat().st_size, 500_000)
                payload = path.read_text(encoding="utf-8")
                self.assertNotIn("\x00", payload)
                self.assertIsNone(re.search(r"asp_[0-9a-f]{32,}", payload))
                if path.suffix == ".md":
                    for target in re.findall(r"\]\(([^)]+)\)", payload):
                        if not target.startswith(("https://", "#")):
                            self.assertTrue((path.parent / target).is_file(), target)
        self.assertRegex((SKILL / "SKILL.md").read_text(encoding="utf-8"), r"\A---\nname: [a-z][a-z0-9-]+\ndescription: [^\n]+\n---\n")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        unittest.main(verbosity=2)
    else:
        suite = unittest.defaultTestLoader.discover(str(ROOT / "local-check"), pattern="test_*.py")
        raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
