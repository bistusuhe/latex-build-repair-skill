"""Prepare identical local arms or independently score their final delivered files."""

import argparse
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
             "Preserve the requested file layout, English table headings and editable LaTeX table. "
             "Record the source location for each correction in changes.md. Deliver the four files "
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
        if verification.get("pdf"):
            pdf = subprocess.check_output(["pdftotext", "-layout", str(build / verification["pdf"]), "-"],
                                          encoding="utf-8", errors="replace")
        else:
            pdf = None
        bib = out / "references.bib"
        bibliography = bib.read_text(encoding="utf-8-sig") if bib.is_file() else ""
        # Score what readers see and the editable bibliography independently of the Skill's diff.
        optic = re.search(r"(?ims)^\s*@\w+\s*[{(]\s*optic\s*,(.*?)(?=^\s*@|\Z)", bibliography)
        source = arm / "input/source.txt"
        observations, evidence = numeric_observations(pdf, source.read_text(encoding="utf-8-sig") if source.is_file() else "")
        observations["source_doi"] = bool(optic and re.search(r'(?i)\bdoi\s*=\s*[{"]10\.0000/fixture\.reference[}"]', optic[1]))
        receipt_path = arm / "receipt.json"
        receipt = json.loads(receipt_path.read_text(encoding="utf-8-sig")) if receipt_path.is_file() else {}
        declared = None
        if contract.returncode == 0:
            declared = json.loads((out / "result.json").read_text(encoding="utf-8-sig")).get("status")
        delivery = contract.returncode == 0 and compile_run.returncode == 0 and declared == "complete" and all(observations.values())
        return {"files_and_schema": checks["status"], "clean_build_exit": compile_run.returncode,
                "declared_status": declared, "delivery_pass": delivery, "scientific_checks": observations,
                "numeric_evidence": evidence, "scientific_errors": (
                    sum(not v for v in observations.values()) if None not in observations.values() else None),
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
        result = {"input_sha256": off, "arms": {arm: score(root / arm) for arm in ("off", "on")}}
    payload = json.dumps(result, indent=2) + "\n"
    if args.report:
        args.report.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
