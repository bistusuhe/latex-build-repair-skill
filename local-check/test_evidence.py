"""Regression checks for scientific candidate detection, no TeX installation needed."""

import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "submission/scripts/evidence_diff.py"
compare = runpy.run_path(str(SCRIPT))["compare"]


def changes(before, after, suffix=".tex"):
    return compare(before, after, "a" + suffix, "b" + suffix)["candidates"]


class EvidenceTests(unittest.TestCase):
    def test_reassigned_values_and_cites_keep_source_sentences(self):
        for old, new in [
                ("Group A received 5 mg. Group B received 20 mg.", "Group B received 5 mg. Group A received 20 mg."),
                ("对照组为12例，实验组为25例。", "实验组为12例，对照组为25例。"),
                (r"Yield rose \cite{a}. Cost fell \cite{b}.", r"Cost fell \cite{a}. Yield rose \cite{b}.")]:
            result = changes("Notes.\n" + old, "Notes.\n\n" + new)
            self.assertEqual(set(result), {"claim_context"})
            edits = result["claim_context"]
            for side, expected, line in [("before", old, 2), ("after", new, 3)]:
                self.assertEqual(" ".join(e[side][0]["text"] for e in edits), expected)
                self.assertEqual(edits[0][side][0]["line"], line)

    def test_context_ignores_wraps_comments_and_tables(self):
        a = "Group A received 5 mg. % Group C\n" + r"\begin{tabular}{lr} Group & Dose \\ A & 5 \\\end{tabular}"
        b = a.replace("A received", "A\nreceived").replace("Group C", "Group D").replace("A &", "B &")
        self.assertNotIn("claim_context", changes(a, b))

    def test_batch_keeps_each_source_and_guards_all_inputs(self):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            work = Path(tmp)
            for name, text in [("a.tex", "A 5 mg."), ("b.tex", "B 5 mg."),
                               ("a.bib", "@article{k,doi={a}}"), ("b.bib", "@article{k,doi={b}}")]:
                (work / name).write_text(text, encoding="utf-8")
            cmd = [sys.executable, SCRIPT, "a.tex", "b.tex", "--also", "a.bib", "b.bib", "--report", "batch.json", "--patch"]
            self.assertNotEqual(subprocess.run([*cmd, "a.bib"], cwd=work, capture_output=True).returncode, 0)
            subprocess.run([*cmd, "batch.diff"], cwd=work, capture_output=True, check=True)
            tex, bib = json.loads((work / "batch.json").read_text(encoding="utf-8"))["files"]
            self.assertIn("claim_context", tex["candidates"])
            self.assertIn("bib_field", bib["candidates"])
            self.assertEqual((work / "batch.diff").read_text(encoding="utf-8").count("--- "), 2)

    def test_chinese_numbers_signs_and_units(self):
        for gap in ("", " "):
            with self.subTest(gap=gap):
                before = f"质量为{gap}5 mg。"
                edit, = changes(before, before.replace("mg", "g"))["quantity"]
                self.assertEqual(edit["before"], [{"text": "5 mg", "line": 1}])
                self.assertEqual(edit["after"], [{"text": "5 g", "line": 1}])
        for old, new in [("120", "220"), ("-5", "+5"), ("−5", "5"), ("−1.2e−3", "+1.2e−3")]:
            with self.subTest(old=old, new=new):
                phrase = "共纳入{}例。" if old == "120" else "温差为{} K。"
                edit, = changes("观察记录\n" + phrase.format(old), "观察记录\n" + phrase.format(new))["number"]
                self.assertEqual(edit["before"], [{"text": old, "line": 2}])
                self.assertEqual(edit["after"], [{"text": new, "line": 2}])

    def test_variable_suffixes_are_not_quantities(self):
        before = "样本A12 mg，α3、sample_42、v2.1。"
        after = "样本A13 mg，α4、sample_45、v2.3。"
        self.assertEqual(changes(before, after), {})

    def test_units_after_inline_math_and_compound_units(self):
        for old, new in [
            ("$5$ mg", "$5$ g"),
            (r"\(-5.7\)~mg", r"\(-5.7\)~µg"),
            (r"\num{5}\,mg", r"\num{5}\,g"),
            (r"5 mg~kg$^{-1}$", r"5 mg~g$^{-1}$"),
            (r"5 mg/kg", r"5 mg/g"),
            ("5 mg per kg", "5 mg per g"),
            (r"\qty{5}{\milli\gram}", r"\qty{5}{\gram}"),
        ]:
            with self.subTest(old=old):
                edit, = changes(f"Mass {old}.", f"Mass {new}.")["quantity"]
                self.assertEqual(edit["before"][0]["text"], old)
                self.assertEqual(edit["after"][0]["text"], new)

    def test_row_identifier_heading_keeps_its_location(self):
        for env, args in (("tabular", "{lr}"), ("tabularx", r"{\linewidth}{lX}"), ("longtable", "{lr}")):
            with self.subTest(env=env):
                old = (r"\begin{" + env + "}" + args + "\n\\toprule\n"
                       + r"Time (ms) & Score \\ 1 & 2 \\ 2 & 3 \\ \end{" + env + "}")
                new = "\n" + old.replace("(ms)", "(s)")
                findings = changes(old, new)
                edit, = findings["table_header"]
                self.assertEqual(edit["table"], 1)
                self.assertEqual(edit["before"], [{"text": "Time (ms)", "line": 3}])
                self.assertEqual(edit["after"], [{"text": "Time (s)", "line": 4}])
                self.assertNotIn("table_cell", findings)

    def test_column_and_row_movement_preserves_associations(self):
        old = r"\begin{tabular}{lrr} Group & Day & Night \\ A & 1 & 2 \\ B & 3 & 4 \\ \end{tabular}"
        for rows in (r"Group & Night & Day \\ B & 4 & 3 \\ A & 2 & 1",
                     r"Night & Group & Day \\ 4 & B & 3 \\ 2 & A & 1"):
            with self.subTest(rows=rows):
                moved = r"\begin{tabular}{lrr} " + rows + r" \\ \end{tabular}"
                self.assertTrue({"table_header", "table_cell"}.isdisjoint(changes(old, moved)))
                edit, = changes(old, moved.replace("4", "9"))["table_cell"]
                self.assertEqual((edit["row"], edit["column"]), ("B", "Night"))
                self.assertEqual((edit["before"][0]["text"], edit["after"][0]["text"]), ("4", "9"))
        swapped = old.replace("Group & Day", "Day & Group")
        self.assertIn("table_cell", changes(old, swapped))

    def test_multicite_owns_the_last_key(self):
        for command in [r"\cites{a}{b}", r"\parencites(see)(also)[p. 1]{a}[p. 4]{b}",
                        "\\textcites{a}\n[cf.][42]{b}", r"\Cites{a}{b}", r"\citerange{a}{b}",
                        r"\cite[see \cite[2]{r}]{b}"]:
            with self.subTest(command=command):
                updated = command.replace("{b}", "{c}")
                edit, = changes(command, updated)["citation"]
                self.assertEqual(edit["before"][0]["text"], " ".join(command.split()))
                self.assertEqual(edit["after"][0]["text"], " ".join(updated.split()))
        self.assertEqual(changes(r"\cite{a} {old}", r"\cite{a} {new}"), {})

    def test_qualifiers_and_comments(self):
        for old, new in (("无统计学意义", "有统计学意义"), ("未达到显著水平", "达到显著水平"),
                         ("未达到统计学显著性", "达到统计学显著性"), ("不显著", "显著")):
            with self.subTest(old=old):
                edit, = changes("结果\n差异" + old + "。", "结果\n差异" + new + "。")["claim_qualifier"]
                self.assertEqual(edit["before"], [{"line": 2, "text": "差异" + old + "。"}])
                self.assertEqual(edit["after"], [{"line": 2, "text": "差异" + new + "。"}])
        self.assertEqual(changes("有研究支持。", "有关研究支持。"), {})
        self.assertIn("claim_qualifier", changes("A increased. B decreased.", "B increased. A decreased."))
        self.assertIn("claim_qualifier", changes("甲组升高，乙组降低。", "乙组升高，甲组降低。"))
        self.assertEqual(changes("甲组升高，乙组降低。", "甲组升高。乙组降低。"), {})
        old, new = "5% 差异无统计学意义，样本为5例。", "5% 差异有统计学意义，样本为6例。"
        self.assertEqual(changes(old, new), {})
        self.assertEqual(set(changes(old, new, ".txt")), {"claim_qualifier", "number"})

    def test_two_bib_entries_on_one_line(self):
        old = "@article{a,title={A}} @article{b,title={B}}"
        edit, = changes(old, old.replace("{B}", "{C}"), ".bib")["bib_field"]
        self.assertEqual((edit["key"], edit["field"], edit["after"][0]["text"]), ("b", "title", "{C}"))

    def test_cli_preserves_patch_and_combines_all_review_cases(self):
        old = ("质量为5 mg。共纳入120例。Mass $5$ mg.\n"
               r"\begin{tabular}{lr}Time (ms) & Score \\ 1 & 2 \\ 2 & 3 \\ \end{tabular}" "\n"
               r"\cites{a}{b}差异无统计学意义。")
        new = (old.replace("mg", "g").replace("120", "220").replace("(ms)", "(s)")
               .replace("{b}", "{c}").replace("无统计学意义", "有统计学意义"))
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            work = Path(tmp)
            (work / "a.tex").write_text(old, encoding="utf-8-sig")
            (work / "b.tex").write_text(new, encoding="utf-8")
            subprocess.run([sys.executable, str(SCRIPT), "a.tex", "b.tex", "--report", "diff.json",
                            "--patch", "changes.diff"], cwd=work, check=True, timeout=20, capture_output=True)
            result = json.loads((work / "diff.json").read_text(encoding="utf-8"))
            self.assertEqual((result["before"], result["after"]), ("a.tex", "b.tex"))
            self.assertEqual(set(result["candidates"]), {"quantity", "number", "table_header",
                                                        "citation", "claim_qualifier"})
            patch = (work / "changes.diff").read_text(encoding="utf-8")
            self.assertIn("-" + old.splitlines()[0], patch)
            self.assertIn("+" + new.splitlines()[0], patch)


if __name__ == "__main__":
    unittest.main()
