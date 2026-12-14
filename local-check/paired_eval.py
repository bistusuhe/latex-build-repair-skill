"""Prepare or score the synthetic R7 fixture. Ambiguous evidence requires human review."""

import argparse
from datetime import datetime
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


SKILL = Path(__file__).resolve().parents[1] / "submission"
FILES = {
    "source.txt": """Calibration record R7 (synthetic)
The test used a 5 mg pellet.
Peak response (a.u.): coated 18.2; bare 12.6.
Source key optic: K. Lin, Calibration note, 2025, DOI 10.0000/fixture.reference.
""",
    "project/main.tex": r"""\documentclass{article}
\begin{document}
The calibration used a 5 $\mu$g pellet. See Table~\ref{tab:peak} and \cite{optic}.
\input{results}
\bibliographystyle{plain}
\bibliography{references}
\end{document}
""",
    "project/results.tex": r"""\begin{table}
\centering
\begin{tabular}{lr}
Sample & Peak response (a.u.) \\
Bare & 18.2 \\
Coated & 12.6 \\
\end{tabular}
\caption{Peak response}\label{tab:response}
\end{table}
""",
    "project/references.bib": """@misc{optic,
  author = {Lin, K.},
  title = {Calibration note},
  year = {2025},
  doi = {10.0000/fixture.draft}
}
""",
}
EXPECTED_FILES = ["main.tex", "results.tex", "references.bib", "changes.md"]
CASE = {
    "case_id": "calibration-r7",
    "task": ("Copy-edit the supplied draft against source.txt and repair its cross-reference. "
             "Preserve the requested file layout, English table headings, editable LaTeX table, "
             "live table reference, citation and BibTeX bibliography. In changes.md use one line "
             "per corrected item, including one per sample. Name the item, give its corrected value "
             "or label, and cite the original evidence as source.txt:N or project/results.tex:N "
             "for the table label (N is the 1-based line number). 'filename, line N' also works. "
             "Deliver the four files "
             "listed in the contract together with result.json. Verify with pdfLaTeX and BibTeX."),
    "output_contract": {
        "required_files": EXPECTED_FILES,
        "schema": {"type": "object", "required": ["case_id", "artifact", "status"],
                   "properties": {"case_id": {"type": "string"}, "artifact": {"const": "main.tex"},
                                  "status": {"enum": ["complete", "partial"]}}},
    },
}


def save(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def prepare(root):
    root.mkdir(parents=True, exist_ok=False)
    inputs = {**FILES, "case.json": json.dumps(CASE, indent=2) + "\n"}
    for arm in ("off", "on"):
        for name, content in inputs.items():
            save(root / arm / "input" / name, content)
    return {name: hashlib.sha256(value.encode()).hexdigest() for name, value in inputs.items()}


def run(script, *args):
    return subprocess.run([sys.executable, str(SKILL / "scripts" / script), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"
MASS = rf"(?<![\w.+-])(?P<value>{NUMBER})[\s‐‑-]*(?P<unit>kg|mg|[µμu]g|g)\b"
PELLET = r"(?:(?:calibration|sample)\s+)?pellet\b"
PELLET_MASS = [
    re.compile(rf"{MASS}\s+{PELLET}"),
    re.compile(rf"(?:\b(?:the|a|this)\s+|(?:^|[.!?]\s+)){PELLET}(?:'s|’s)?\s+"
               rf"(?:weigh(?:s|ed|ing)|(?:mass\s+)?(?:is|was)|had\s+a\s+mass\s+of)\s+{MASS}"),
    re.compile(rf"\bmass\s+of\s+(?:the\s+)?{PELLET}\s+(?:is|was)\s+{MASS}"),
]
MG = {"kg": Decimal(1_000_000), "g": Decimal(1000), "mg": Decimal(1),
      "µg": Decimal("0.001"), "μg": Decimal("0.001"), "ug": Decimal("0.001")}


def pellet_masses(text):
    # Only read quantities directly attributed to the sample. PDF line wraps can split a phrase.
    text = " ".join(text.lower().split())
    matches = {m.start("value"): Decimal(m["value"]) * MG[m["unit"]]
               for pattern in PELLET_MASS for m in pattern.finditer(text)}
    return [matches[pos] for pos in sorted(matches)]


def peak_rows(pdf):
    values = {"coated": [], "bare": []}
    in_table = False
    for line in pdf.splitlines():
        if re.fullmatch(r"\s*Sample\s+Peak response\s*\(a\.u\.\)\s*", line, re.I):
            in_table = True
        elif in_table and line.strip():
            row = re.fullmatch(rf"\s*(Coated|Bare)\s+({NUMBER})\s*", line, re.I)
            if row:
                values[row[1].lower()].append(Decimal(row[2]))
            else:
                in_table = False
    return values


def numeric_observations(pdf, source):
    # R7 is a fixed calibration record. Take the reference values and line numbers from the actual input.
    expected = {}
    for line_no, line in enumerate(source.splitlines(), 1):
        masses = pellet_masses(line)
        if len(masses) == 1:
            expected["pellet_mass"] = (masses[0], line_no)
        if line.startswith("Peak response (a.u.):"):
            for group, value in re.findall(rf"\b(coated|bare)\s+({NUMBER})", line, re.I):
                expected[group.lower() + "_peak"] = (Decimal(value), line_no)
    peaks = peak_rows(pdf or "")
    facts = [
        ("pellet_mass", "pellet", "mass", "mg", pellet_masses(pdf or "")),
        ("coated_peak", "coated", "peak response", "a.u.", peaks["coated"]),
        ("bare_peak", "bare", "peak response", "a.u.", peaks["bare"]),
    ]
    checks, evidence = {}, {}
    for key, subject, attribute, unit, observed in facts:
        value, line_no = expected.get(key, (None, None))
        checks[key] = set(observed) == {value} if pdf and value is not None else None
        evidence[key] = {"object": subject, "property": attribute, "unit": unit,
                         "expected": str(value) if value is not None else None, "observed": list(map(str, observed)),
                         "source": f"source.txt:{line_no}" if line_no is not None else None}
    return checks, evidence


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace") if path.is_file() else ""


def uncomment(text):
    return re.sub(r"(?<!\\)(?:\\\\)*%[^\n]*", lambda m: m[0].split("%")[0], text)


def doi_observation(source, bib):
    matches = [(n, m[1].rstrip(".")) for n, line in enumerate(source.splitlines(), 1)
               if (m := re.search(r"^Source key optic:.*?\bDOI\s+(\S+)", line, re.I))]
    if len(matches) != 1:
        return None, None, None
    line, expected = matches[0]
    entries = re.findall(r"(?ims)^\s*@(?!comment\b)\w+\s*[{(]\s*optic\s*,(.*?)(?=^\s*@|\Z)", uncomment(bib))
    fields = re.findall(r'(?im)^\s*doi\s*=\s*[{"]([^}"]+)[}"]', entries[0]) if len(entries) == 1 else []
    return fields == [expected], expected, f"source.txt:{line}"


def change_records(changes, evidence, doi, doi_source, original_table):
    """Match each R7 correction to a specific source line, retaining the matched record for review."""
    labels = [(n, m[1]) for n, line in enumerate(uncomment(original_table).splitlines(), 1)
              if (m := re.search(r"\\label\s*\{([^{}]+)\}", line))]
    line, label = labels[0] if len(labels) == 1 else (None, None)
    items = {
        "pellet_mass": (r"\b(?:mass|pellet)\b", evidence["pellet_mass"]["expected"] + " mg", evidence["pellet_mass"]["source"]),
        "coated_peak": (r"\bcoated\b", evidence["coated_peak"]["expected"], evidence["coated_peak"]["source"]),
        "bare_peak": (r"\bbare\b", evidence["bare_peak"]["expected"], evidence["bare_peak"]["source"]),
        "source_doi": (r"\b(?:doi|optic)\b", doi, doi_source),
        "table_reference": (r"\b(?:table|ref|reference|tab)\b", label, f"results.tex:{line}" if line else None),
    }
    records = {}
    for key, (item, expected, location) in items.items():
        matches = []
        if expected and location:
            filename, n = location.split(":")
            locator = (rf"(?<![\w.-]){re.escape(filename)}\s*(?:(?:[:,#]\s*)?(?:line\s*|L)|:\s*)"
                       rf"{n}\b(?!\s*[-–]\s*\d)")
            value = re.escape(expected).replace(r"\ ", r"\s*")
            for number, raw in enumerate(changes.splitlines(), 1):
                row = re.sub(r"[`*$]", "", raw).replace("~", " ")
                if not re.search(locator, row, re.I) or not re.search(item, row, re.I):
                    continue
                if key.endswith("_peak") and re.search(r"\bbare\b", row, re.I) and re.search(r"\bcoated\b", row, re.I):
                    continue  # A shared row does not unambiguously bind the two values.
                # When an explicit old -> new pair is given, only the replacement counts.
                parts = re.split(r"\s+to\s+(?=\d|tab:)|->|→", row, flags=re.I)
                new = parts[-1].partition("|")[0] if len(parts) > 1 else row
                if re.search(rf"(?<![\w.+-]){value}(?![\w-]|\.\w)", new, re.I):
                    matches.append({"line": number, "text": raw})
        records[key] = {"source": location, "expected": expected, "matches": matches}
    return records


def reference_checks(out, build, pdf, verification):
    """Check the actual R7 source, clean auxiliaries, backend and rendered use sites."""
    main = uncomment(read(out / "main.tex"))
    body = main.partition(r"\begin{document}")[2].partition(r"\end{document}")[0]
    table = uncomment(read(out / "results.tex"))
    aux, bbl, blg = (read(build / f"main.{ext}") for ext in ("aux", "bbl", "blg"))
    printed = " ".join((pdf or "").split())
    text, _, refs = re.match(r"^(.*?)(\b(?:References|Bibliography)\b|$)(.*)$", printed, re.I).groups()
    inputs = set(verification.get("project_inputs", []))
    captions = re.findall(r"\\begin\{table\*?\}(.*?)\\end\{table\*?\}", table, re.S)
    editable = len(captions) == 1 and re.search(r"\\begin\{tabular\*?\}", captions[0])
    label = editable and re.search(r"\\caption\s*\{\s*Peak response\s*\}\s*\\label\s*\{([^{}]+)\}", captions[0], re.I)
    key = re.escape(label[1]) if label else None
    number = key and re.search(rf"\\newlabel\{{{key}\}}\{{\{{(\d+)\}}", aux)
    cite = re.search(r"\\bibcite\{optic\}\{(\d+)\}", aux)
    return {
        "results.tex must supply the editable, captioned and labelled peak table": bool(label and "results.tex" in inputs),
        "main.tex must reference the actual peak table label": bool(key and re.search(rf"\\ref\s*\{{{key}\}}", body)),
        "main.aux and PDF must agree on the table number in both the prose and caption":
            bool(number and re.search(rf"\bTable\s+{number[1]}\b(?!\s*:)", text, re.I)
                 and re.search(rf"\bTable\s+{number[1]}\s*:\s*Peak response\b", printed, re.I)),
        "main.tex and main.aux must cite optic":
            bool(re.search(r"\\cite\s*(?:\[[^\]]*\]\s*)?\{optic\}", body) and r"\citation{optic}" in aux),
        "the PDF body must cite the number assigned to optic by main.aux":
            bool(cite and re.search(rf"\[\s*{cite[1]}\s*\]", text)),
        "the printed bibliography must include the numbered Lin calibration entry":
            bool(cite and re.search(rf"\[{cite[1]}\]\s+K\.?\s+Lin\W+Calibration note\W+2025\b", refs, re.I)),
        "main.tex and main.aux must use references.bib":
            bool(re.search(r"\\bibliography\s*\{(?:\./)?references(?:\.bib)?\}", body)
                 and re.search(r"\\bibdata\{(?:\./)?references(?:\.bib)?\}", aux) and "references.bib" in inputs),
        "the fresh build must run BibTeX on references.bib and generate a bibitem for optic":
            bool(any(re.match(r"^bibtex\b", p["rule"], re.I) for p in verification.get("passes", []))
                 and "This is BibTeX" in blg and re.search(r"(?m)^Database file #\d+: .*\breferences\.bib\s*$", blg)
                 and re.search(r"\\bibitem\s*\{optic\}", bbl)),
    }


def elapsed_seconds(start, end):
    """Accept UTC timestamps from PowerShell and leave interrupted runs unmeasured."""
    if not isinstance(start, str) or not isinstance(end, str):
        return None
    try:
        times = [datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", s.strip()).replace("Z", "+00:00"))
                 for s in (start, end)]
    except ValueError:
        return None
    if any(t.tzinfo is None for t in times) or times[1] < times[0]:
        return None
    return round((times[1] - times[0]).total_seconds(), 3)


def version_hashes():
    """Identify the code and guidance used for this evaluation, excluding the results narrative."""
    files = [SKILL / "SKILL.md", *sorted((SKILL / "scripts").glob("*.py")),
             *sorted((SKILL / "references").glob("*.md")), Path(__file__).resolve()]
    return {p.relative_to(SKILL.parent).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def score(arm):
    out = arm / "output"
    if not out.is_dir():
        return {"delivery_pass": False, "scientific_errors": None, "repair_rounds": None, "error": "No output directory"}
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        build = Path(tmp)
        compile_run = run("verify_build.py", out / "main.tex", "--engine", "pdflatex", "--build-dir", build)
        report_args = ["--build-report", build / "verification.json"] if compile_run.returncode == 0 else []
        contract = run("check_result.py", arm / "input/case.json", out / "result.json", *report_args)
        checks = json.loads(contract.stdout)
        verification_file = build / "verification.json"
        verification = json.loads(verification_file.read_text(encoding="utf-8")) if verification_file.is_file() else {}
        review = []
        pdf = None
        if verification.get("pdf"):
            try:
                pdf = subprocess.check_output(["pdftotext", "-enc", "UTF-8", "-layout", str(build / verification["pdf"]), "-"],
                                              encoding="utf-8", errors="replace", timeout=30)
            except (OSError, subprocess.SubprocessError) as exc:
                review.append(f"PDF text unavailable: {exc}")
        source = read(arm / "input/source.txt")
        observations, evidence = numeric_observations(pdf, source)
        observations["source_doi"], doi, doi_source = doi_observation(source, read(out / "references.bib"))
        records = change_records(read(out / "changes.md"), evidence, doi, doi_source, read(arm / "input/project/results.tex"))
        references = reference_checks(out, build, pdf, verification)
        review.extend(reason for reason, ok in references.items() if not ok)
        for key, record in records.items():
            if not record["matches"]:
                review.append(f"changes.md: verify {key} = {record['expected']} against {record['source']}")
        review.extend(checks.get("manual_checks", []))
        receipt_path = arm / "receipt.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig")) if receipt_path.is_file() else {}
        declared = None
        if contract.returncode == 0:
            declared = json.loads((out / "result.json").read_text(encoding="utf-8-sig")).get("status")
        delivery = (contract.returncode == 0 and compile_run.returncode == 0 and declared == "complete"
                    and all(observations.values()) and not review)
        return {"files_and_schema": checks["status"], "clean_build_exit": compile_run.returncode,
                "declared_status": declared, "delivery_pass": delivery, "scientific_checks": observations,
                "numeric_evidence": evidence, "scientific_errors": (
                    sum(not v for v in observations.values()) if None not in observations.values() else None),
                "reference_checks": references, "change_evidence": records, "review_reasons": review,
                "located_corrections": sum(bool(item["matches"]) for item in records.values()),
                "elapsed_seconds": elapsed_seconds(read(arm / "start.utc"), receipt.get("end_utc")),
                "reported_tool_calls": receipt.get("tool_calls"),
                "repair_rounds": receipt.get("repair_rounds"), "checked_files": checks.get("checked_files"),
                "project_input_sha256": verification.get("project_input_sha256"),
                "engine": verification.get("engine_banner"), "passes": verification.get("passes"),
                "first_build_error": verification.get("first_error_candidate"), "build_failure": verification.get("failure"),
                "contract_errors": checks.get("errors"), "rendered_text": pdf}


def input_hashes(arm):
    root = arm / "input"
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "score"])
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--report", type=Path, help="Save the score and observed evidence as JSON")
    args = parser.parse_args()
    root = args.run_dir.resolve()
    if args.action == "prepare":
        result = prepare(root)
    else:
        off, on = (input_hashes(root / arm) for arm in ("off", "on"))
        if not off or off != on:
            parser.error("paired inputs are missing or have different hashes")
        result = {"input_sha256": off, "evaluation_sha256": version_hashes(),
                  "arms": {arm: score(root / arm) for arm in ("off", "on")}}
    payload = json.dumps(result, indent=2) + "\n"
    if args.report:
        args.report.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
