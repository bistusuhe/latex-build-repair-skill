"""Run a clean latexmk build and report independently checkable evidence."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import time


ENGINES = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}
LOCATION = re.compile(r"^(.+?\.(?:tex|cls|sty|bbl|ltx)):(\d+):\s*(.+)$", re.I)
CAUSES = {
    "cache_unwritable": r"no\s+(?:writable|writeable)\s+cache path",
    "missing_class": r"File [`'‘].+?\.cls['’] not found",
    "missing_package": r"File [`'‘].+?\.sty['’] not found",
    "missing_font": r"(?:fontspec.+?(?:error|font)|font.+?(?:not found|not loadable)|cannot find (?:font|the font))",
    "missing_file": r"(?:^No file |File [`'‘].+?['’] not found|I can't find file|couldn't open (?:database|style) file)",
    "package_conflict": r"Option clash for package|already defined|incompatible package",
    "undefined_command": r"Undefined control sequence",
    "permission": r"Permission denied|can't write on file|I can't write",
    "bibliography_backend": r"Could not open (?:biber|bibtex) log file|Error return from ['\"](?:biber|bibtex)\b|^\s*(?:ERROR -|I found no \S+ command)",
}
DIAGNOSTICS = {
    # \include can silently omit a complete chapter while TeX still exits 0.
    "missing_source": re.compile(r'^No file .+\.(?:tex|ltx)"?\.?$', re.I),
    "unresolved": re.compile(r"(?:citation|reference).*\bundefined\b|undefined (?:citations?|references?)", re.I),
    "duplicate_label": re.compile(r"multiply[- ]defined|multiply defined labels", re.I),
    "rerun_needed": re.compile(r"rerun to get|please (?:\(re\)run|rerun|run) (?:biber|(?:la)?tex|bibtex)|label\(s\) may have changed", re.I),
    "missing_glyph": re.compile(r"missing character:|does not contain requested", re.I),
    "layout": re.compile(r"(?:over|under)full \\[hv]box", re.I),
    "error": re.compile(r"^!|\b(?:LaTeX|Package .+?|Class .+?) Error:|\bEmergency stop\b|no\s+(?:writable|writeable)\s+cache path|^\s*ERROR -|Could not open (?:biber|bibtex) log file|Error return from ['\"](?:biber|bibtex)\b|^\s*I found no \S+ command", re.I),
}
REVIEW = {"error", "unresolved", "duplicate_label", "rerun_needed", "missing_glyph",
          "missing_source", "external_input", "omitted_include"}


def resolved_labels(aux, build, omissions=None):
    """Read label numbers from the final aux tree. Never execute auxiliary TeX."""
    labels, seen, pending = {}, set(), [aux]
    while pending:
        path = pending.pop().resolve()
        if path in seen or not path.is_relative_to(build) or path.suffix != ".aux":
            continue
        seen.add(path)
        for line_no, line in enumerate(read_text(path).splitlines(), 1):
            include = re.match(r"\s*\\@input\{([^{}]+)\}", line)
            if include:
                child = (build / include[1]).resolve()
                if child.suffix == ".aux" and child.is_relative_to(build):
                    pending.append(child)
                    # LaTeX writes \@input even for chapters skipped by \includeonly.
                    # The recorder can list their .tex files despite no typesetting.
                    if omissions is not None and not child.is_file():
                        omissions.append({"category": "omitted_include",
                                          "file": path.relative_to(build).as_posix(), "line": line_no,
                                          "message": f"No fresh {include[1]} for this include. Check "
                                                     r"\includeonly and confirm the required chapter in the PDF."})
            label = re.match(r"\s*\\newlabel\{([^{}]+)\}\s*\{\s*\{", line)
            if not label:
                continue
            # Numbers can contain formatting macros with their own groups.
            depth = 1
            for token in re.finditer(r"\\.|[{}]", line[label.end():]):
                if token[0] == "{":
                    depth += 1
                elif token[0] == "}":
                    depth -= 1
                if depth == 0:
                    labels[label[1]] = {"number": line[label.end():label.end() + token.start()],
                                        "file": path.relative_to(build).as_posix(), "line": line_no}
                    break
    return labels


def text_pattern(needle):
    """Match a literal phrase without taking a suffix or prefix of a printed number."""
    pattern = re.escape(needle)
    if needle[0].isascii() and needle[0].isalnum():
        pattern = r"(?<![A-Za-z0-9])" + pattern
    if needle[0].isdigit():
        # A decimal separator, an explicit sign or a grouped integer changes the value.
        pattern = r"(?<![.+−-])(?<!\d,)" + pattern
    if needle[-1].isascii() and needle[-1].isalnum():
        pattern += r"(?![A-Za-z0-9])"
    if needle[-1].isdigit():
        pattern += r"(?![.,]\d)"
    elif re.search(r"\d[.,]$", needle):
        # The full stop in "See Table 1." must not match the prefix of "See Table 1.1."
        pattern += r"(?!\d)"
    return re.compile(pattern)


def pdf_text_checks(pdf, phrases, timeout):
    error, pages = None, []
    try:
        extract = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", str(pdf), "-"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        if extract.returncode:
            error = extract.stderr.strip() or f"pdftotext exit {extract.returncode}"
        else:
            pages = [" ".join(p.split()) for p in extract.stdout.split("\f")]
    except (OSError, subprocess.TimeoutExpired) as exc:
        error = str(exc)
    results = []
    for phrase in phrases:
        pattern = text_pattern(" ".join(phrase.split()))
        found = [i for i, page in enumerate(pages, 1) if pattern.search(page)]
        item = {"kind": "pdf_text", "expected": phrase, "pdf_pages": found,
                "status": "unavailable" if error else "passed" if found else "mismatch"}
        if error:
            item["detail"] = error
        results.append(item)
    return results


def entry_class(entry, project):
    source = read_text(entry)
    # Preserve line breaks and disregard commented example declarations.
    source = re.sub(r"(?<!\\)(?:\\\\)*%[^\n]*", lambda m: m[0].split("%")[0], source)
    declarations = list(re.finditer(r"\\documentclass\s*(?:\[([^\]]*)\]\s*)?\{([\w.-]+)\}", source))
    if len(declarations) != 1:
        return None
    decl = declarations[0]
    return {"name": decl[2], "options": [v.strip() for v in (decl[1] or "").split(",") if v.strip()],
            "file": entry.relative_to(project).as_posix(), "line": source.count("\n", 0, decl.start()) + 1}


def reference_sites(root, hashes, expectations):
    """Find literal prose around a reference, excluding commented and example text."""
    sites = [[] for _ in expectations]
    if not expectations:
        return sites
    ignore = re.compile(r"\\begin\s*\{(verbatim\*?|Verbatim\*?|lstlisting|minted)\}.*?\\end\s*\{\1\}"
                        r"|\\verb(?![a-zA-Z])\*?(\S)[^\n]*?\2|\\[\\%]|%[^\n]*", re.S)
    for name in hashes:
        if Path(name).suffix.lower() not in {".tex", ".ltx"}:
            continue
        source = ignore.sub(lambda m: " " + "\n" * m[0].count("\n"), read_text(root / name)).replace("~", " ")
        for index, (key, phrase) in enumerate(expectations):
            prefix, suffix = (r"\s+".join(map(re.escape, p.split(" "))) for p in phrase.split("{ref}"))
            pattern = prefix + r"\\ref\*?\s*\{" + re.escape(key) + r"\}" + suffix
            for match in re.finditer(pattern, source):
                sites[index].append({"file": name, "line": source.count("\n", 0, match.start()) + 1})
    return sites


def manuscript_checks(args, declaration, classes, packages, labels, hashes, pdf, unused_options, root):
    checks = []

    def check(kind, name, expected, observed, location=None):
        item = {"kind": kind, "name": name, "expected": expected, "observed": observed,
                "status": "passed" if expected == observed else "mismatch"}
        if location:
            item["location"] = location
        checks.append(item)

    if args.expect_class:
        loaded = next(iter(classes), None)
        check("document_class", "first declared class in log", args.expect_class, loaded, classes.get(loaded))
        if declaration:
            check("entry_class", "documentclass", args.expect_class, declaration["name"], declaration)
    for option in args.expect_class_option:
        observed = "unavailable" if declaration is None else "absent"
        if declaration and option in declaration["options"]:
            observed = "unused" if option in unused_options else "declared"
        check("class_option", option, "declared", observed, declaration)
    for name in args.expect_package:
        check("package", name, True, name in packages, packages.get(name))
    for name, number in args.expect_label:
        label = labels.get(name, {})
        check("label", name, number, label.get("number"), label)
    for name, digest in args.expect_input:
        check("input_sha256", name, digest.lower(), hashes.get(name))
    phrases = list(args.expect_text)
    sites = reference_sites(root, hashes, args.expect_ref)
    for (key, phrase), locations in zip(args.expect_ref, sites):
        number = labels.get(key, {}).get("number")
        check("reference_site", key, phrase, phrase if locations and number else None, locations)
        if number:
            phrases.append(phrase.replace("{ref}", number))
    if phrases:
        checks.extend(pdf_text_checks(pdf, phrases, args.timeout))
    return checks


def read_text(path):
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


WARNING_START = re.compile(r"^(?:(?:LaTeX(?: Font)?|Package\s+\S+|Class\s+\S+)\s+Warning\b|Warning[: -])", re.I)
LOG_BOUNDARY = re.compile(r"^(?:!|l\.\d+|(?:Package|Class|LaTeX|Document Class|File)\b|"
                          r"Overfull|Underfull|Missing character:|\[\d|\(\.?[/\\]|\\)", re.I)


def log_records(text):
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        start = i
        raw = lines[i]
        located = LOCATION.match(raw)
        message = located[3] if located else raw
        parts = [message.strip()]
        i += 1
        if message.startswith("No file "):
            # TeX hard-wraps long paths at max_print_line, commonly 79 characters.
            while i < len(lines) and len(lines[i - 1]) >= 79 and lines[i].strip() and not parts[-1].endswith("."):
                parts.append(lines[i].strip())
                i += 1
        elif WARNING_START.match(message.lstrip()):
            while i < len(lines) and not parts[-1].endswith("."):
                continuation = lines[i].strip()
                if (not continuation or LOCATION.match(continuation) or WARNING_START.match(continuation)
                        or LOG_BOUNDARY.match(continuation) or continuation == ")"):
                    break
                # LaTeX packages often indent continuation text with "(package)".
                parts.append(re.sub(r"^\([\w.-]+\)\s+", "", continuation))
                i += 1
        yield start + 1, i, located, parts


def diagnostics(text, log_file=None):
    results = []
    for start, end, located, parts in log_records(text):
        message = "".join(parts) if parts[0].startswith("No file ") else " ".join(parts)
        # A TeX hard wrap can also split a word such as "undefined".
        joined = "".join(parts)
        category = next((name for name, pattern in DIAGNOSTICS.items()
                         if pattern.search(message) or (len(parts) > 1 and pattern.search(joined))), None)
        if category is None and located:
            category = "warning" if "warning" in message.lower() else "error"
        if category is None:
            continue
        item = {"category": category, "message": message, "log_line": start, "log_end_line": end}
        if log_file:
            item["log_file"] = log_file
        if located:
            item.update(file=located[1], line=int(located[2]))
        else:
            source_line = re.search(r"\b(?:input )?lines? (\d+)", message)
            if source_line:
                item["line"] = int(source_line[1])
        results.append(item)
    return results


DOCUMENT_SUFFIXES = {".tex", ".ltx", ".cls", ".clo", ".sty", ".def", ".cfg", ".bib", ".bbl",
                     ".bst", ".bbx", ".cbx", ".lbx", ".pdf", ".png", ".jpg", ".jpeg", ".eps",
                     ".svg", ".csv", ".tsv", ".dat", ".tikz", ".pgf"}


def distribution_root():
    """Locate the installed package tree without treating TEXMFHOME as portable."""
    try:
        result = subprocess.run(["kpsewhich", "-var-value=TEXMFDIST"], capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=5)
        path = Path(result.stdout.strip())
        if not result.returncode and path.is_absolute() and path.parent != path:
            return path
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def build_inputs(entry, recorder, bibliography_log, database, project, build, rc_files, cwd=None):
    # The .fls covers TeX. The latexmk database also records backend inputs such as local .bst files.
    paths = [line[6:] for line in recorder.splitlines() if line.startswith("INPUT ")]
    paths.extend(re.findall(r"^Database file #\d+: (.+)$", bibliography_log, re.M))
    paths.extend(re.findall(r"Found BibTeX data source '([^']+)'", bibliography_log))
    paths.extend(rc_files)
    recorded_md5 = re.findall(r'^  "([^"\n]+)"\s+\S+\s+\d+\s+([a-fA-F0-9]{32})\s+"', database, re.M)
    inputs = {entry.relative_to(project).as_posix(): set()}
    external = set()
    dist = distribution_root() if paths else None
    for path, digest in [(path, None) for path in paths] + recorded_md5:
        # Keep the spelling TeX used, including project-local symlinks.
        raw = Path(path.strip())
        original = (cwd or project) / raw
        candidate = Path(os.path.abspath(original))
        resolved = original.resolve()
        if candidate.is_relative_to(build) and resolved.is_relative_to(build):
            continue
        if candidate.is_relative_to(project) and (not resolved.is_relative_to(project)
                                                   or resolved != candidate.resolve()):
            external.add(raw.as_posix())
            continue
        if not candidate.is_relative_to(project):
            # Always surface escaping relative paths. Absolute TeX distribution files
            # are environment dependencies. A local absolute style must still be noted.
            if not raw.is_absolute():
                external.add(raw.as_posix())
            elif raw.suffix.lower() in DOCUMENT_SUFFIXES or path in rc_files:
                installed = (candidate.is_relative_to(dist) if dist else
                             any(part.lower() == "texmf-dist" for part in candidate.parts))
                if not installed:
                    external.add(candidate.as_posix())
            continue
        if candidate.is_dir():
            continue
        checksums = inputs.setdefault(candidate.relative_to(project).as_posix(), set())
        if digest:
            checksums.add(digest.lower())
    return inputs, sorted(external)


def input_hashes(project, inputs, started_ns, custom_rc):
    hashes = {}
    for name, recorded in inputs.items():
        sha256 = hashlib.sha256()
        # Compare with latexmk's own build-time observation when available.
        md5 = hashlib.md5(usedforsecurity=False)
        path = project / name
        if not path.resolve().is_relative_to(project):
            raise ValueError(f"Project input resolves outside the project: {name}")
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                sha256.update(chunk)
                md5.update(chunk)
            matches = recorded == {md5.hexdigest()}
            if recorded and not matches and os.name == "nt":
                # Perl on Windows can hash CRLF as LF. The delivery SHA-256 always uses raw bytes.
                stream.seek(0)
                translated = hashlib.md5(usedforsecurity=False)
                for line in stream:
                    translated.update(line[:-2] + b"\n" if line.endswith(b"\r\n") else line)
                matches = recorded == {translated.hexdigest()}
        # A project rc may configure latexmk to omit selected lines from its MD5.
        if not matches and ((recorded and not custom_rc) or path.stat().st_mtime_ns >= started_ns):
            raise ValueError(f"Cannot confirm the compiled bytes of {name}. Rebuild from stable inputs")
        hashes[name] = sha256.hexdigest()
    return hashes


def first_error(findings, project):
    candidates = [item for item in findings if item["category"] in {"error", "missing_source"}]
    if not candidates:
        return None
    actionable = [item for item in candidates if not re.search(
        r"emergency stop|fatal error occurred|^!\s*==>.*fatal|^\s*error:\s*\[?\d+\]?\s*.*logfile",
        item["message"], re.I)]
    root = (actionable or candidates)[0].copy()
    root["kind"] = next((kind for kind, clue in CAUSES.items() if re.search(clue, root["message"], re.I)), "tex_error")
    if "file" in root and "line" in root:
        source = (project / root["file"]).resolve()
        if source.is_relative_to(project) and source.is_file():
            lines = read_text(source).splitlines()
            if 1 <= root["line"] <= len(lines):
                root["source_line"] = lines[root["line"] - 1][:300]
    return root


def run_build(command, project, timeout):
    process = subprocess.Popen(
        command, cwd=project, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", start_new_session=os.name != "nt",
    )
    try:
        output, _ = process.communicate(timeout=timeout)
        return process.returncode, output, None
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        output, _ = process.communicate()
        return process.returncode, output, f"Build exceeded {timeout} seconds"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("entry", type=Path)
    parser.add_argument("--engine", choices=ENGINES, required=True)
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--cwd", type=Path, help="Required project working directory (defaults to the entry file's directory)")
    parser.add_argument("--project-root", type=Path, help="Delivered tree containing the working directory and shared files")
    parser.add_argument("--partial", action="store_true", help="Intentional subset build, allow omitted includes and report them")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--project-rc", action="store_true", help="Load inspected, trusted latexmk rc files")
    parser.add_argument("--expect-class", metavar="NAME", help="Required primary document class")
    parser.add_argument("--expect-class-option", action="append", default=[], metavar="OPTION",
                        help="Required literal option in the entry's documentclass declaration")
    parser.add_argument("--expect-package", action="append", default=[], metavar="NAME", help="Required loaded package")
    parser.add_argument("--expect-label", action="append", nargs=2, default=[], metavar=("KEY", "NUMBER"),
                        help="Check a label against its required final number")
    parser.add_argument("--expect-input", action="append", nargs=2, default=[], metavar=("PATH", "SHA256"),
                        help="Check a pinned template or other compiled input against its supplied original")
    parser.add_argument("--expect-text", action="append", default=[], metavar="PHRASE",
                        help="Check text required on a rendered PDF page using pdftotext")
    parser.add_argument("--expect-ref", action="append", nargs=2, default=[], metavar=("KEY", "PHRASE"),
                        help="Check a literal reference in the source and PDF, e.g. 'See Table {ref}.'")
    args = parser.parse_args()
    entry = args.entry.resolve()
    build = args.build_dir.resolve()
    project = args.cwd.resolve() if args.cwd else entry.parent
    root = args.project_root.resolve() if args.project_root else project
    if not project.is_relative_to(root):
        parser.error("--project-root must contain the working directory")
    if not entry.is_file() or entry.suffix.lower() != ".tex":
        parser.error("entry must be an existing .tex file")
    if not project.is_dir() or not entry.is_relative_to(project):
        parser.error("entry must be inside the specified working directory")
    if args.timeout < 1:
        parser.error("timeout must be a positive number of seconds")
    if any(not phrase.strip() for phrase in args.expect_text):
        parser.error("--expect-text requires a nonempty phrase")
    args.expect_ref = [(key, " ".join(phrase.split())) for key, phrase in args.expect_ref]
    for key, phrase in args.expect_ref:
        if not key.strip() or phrase.count("{ref}") != 1 or not phrase.replace("{ref}", "").strip():
            parser.error("--expect-ref requires a label and a contextual phrase with one {ref} placeholder")
    for name, digest in args.expect_input:
        if Path(name).anchor or ".." in Path(name).parts or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            parser.error("--expect-input requires a project-relative path and a SHA-256 digest")
    args.expect_input = [(Path(name).as_posix(), digest) for name, digest in args.expect_input]
    try:
        build.mkdir(parents=True, exist_ok=True)
        if any(build.iterdir()):
            parser.error("build directory must be empty for a clean verification")
    except OSError as exc:
        parser.error(str(exc))

    command = ["latexmk"]
    if not args.project_rc:
        command.append("-norc")
    try:
        # A relative outdir avoids re-encoding Unicode project ancestors in TeX Live on Windows.
        output_dir = Path(os.path.relpath(build, project)).as_posix()
    except ValueError:  # Different Windows drives have no relative path.
        output_dir = build.as_posix()
    command.extend([
        ENGINES[args.engine], "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
        "-recorder", "-latexoption=-no-shell-escape", f"-outdir={output_dir}", f"./{entry.relative_to(project).as_posix()}",
    ])
    pdf = build / f"{entry.stem}.pdf"
    log = build / f"{entry.stem}.log"
    recorder = build / f"{entry.stem}.fls"
    output = ""
    return_code = None
    failure = None
    missing = [tool for tool in ("latexmk", args.engine) if not shutil.which(tool)]
    started_ns = time.time_ns()
    if missing:
        failure = "Missing executable(s): " + ", ".join(missing)
    else:
        try:
            return_code, output, failure = run_build(command, project, args.timeout)
        except OSError as exc:
            failure = str(exc)

    final_log = read_text(log)
    bibliography_log = read_text(build / f"{entry.stem}.blg")
    recorder_text = read_text(recorder)
    rc_list = re.search(r"(?m)^Rc files read:\n((?:[ \t]+[^\n]+\n)+)", output) if args.project_rc else None
    rc_files = [line.strip() for line in rc_list[1].splitlines() if line.strip() != "NONE"] if rc_list else []
    inputs, external = build_inputs(entry, recorder_text, bibliography_log,
                                    read_text(build / f"{entry.stem}.fdb_latexmk"), root, build, rc_files, project)
    hashes = {}
    if return_code == 0 and not failure:
        if not any(line.startswith("INPUT ") for line in recorder_text.splitlines()):
            failure = "Missing TeX recorder inputs; rebuild with -recorder"
        else:
            try:
                hashes = input_hashes(root, inputs, started_ns, args.project_rc)
            except (OSError, ValueError) as exc:
                failure = f"Could not bind build inputs: {exc}"
    pdf_hash = None
    if pdf.is_file():
        with pdf.open("rb") as stream:
            if stream.read(5) == b"%PDF-":
                stream.seek(0)
                digest = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
                pdf_hash = digest.hexdigest()
    failed = failure is not None or return_code != 0 or not pdf_hash or not final_log
    findings = diagnostics(final_log, log.name)
    findings.extend(diagnostics(bibliography_log, f"{entry.stem}.blg"))
    for path in external:
        findings.append({"category": "external_input", "file": path,
                         "message": f"Input outside the project: {path}. Bundle it or verify the external requirement."})
    if failed:
        findings.extend(diagnostics(output, "build-output.txt"))
    root_cause = first_error(findings, project)
    if missing:
        root_cause = {"kind": "missing_executable", "message": failure}
    status = "failed" if failed else "verified"
    classes, packages = {}, {}
    for line_no, line in enumerate(final_log.splitlines(), 1):
        declaration = re.match(r"^(Document Class|Package):\s+(\S+)\s*(.*)$", line)
        if declaration:
            inventory = classes if declaration[1] == "Document Class" else packages
            inventory.setdefault(declaration[2], {"file": log.name, "line": line_no, "description": declaration[3]})
    omissions = []
    labels = resolved_labels(build / f"{entry.stem}.aux", build, omissions)
    if not args.partial:
        findings.extend(omissions)
    declaration = entry_class(entry, root)
    unused = {opt.strip() for group in re.findall(r"Unused global option\(s\):\s*\[([^\]]*)\]", final_log)
              for opt in group.split(",")}
    checks = [] if failed else manuscript_checks(args, declaration, classes, packages, labels, hashes, pdf, unused, root)
    if not failed and (any(item["category"] in REVIEW for item in findings)
                       or any(check["status"] != "passed" for check in checks)):
        status = "needs_review"
    replay = [entry.relative_to(root).as_posix(), "--cwd", project.relative_to(root).as_posix(), "--engine", args.engine,
              "--build-dir", "<fresh-build-dir>", "--timeout", str(args.timeout)]
    if root != project:
        replay.extend(["--project-root", "."])
    if args.partial:
        replay.append("--partial")
    if args.project_rc:
        replay.append("--project-rc")
    if args.expect_class:
        replay.extend(["--expect-class", args.expect_class])
    for flag, values in [("--expect-class-option", args.expect_class_option),
                         ("--expect-package", args.expect_package), ("--expect-text", args.expect_text)]:
        for value in values:
            replay.extend([flag, value])
    for flag, pairs in [("--expect-label", args.expect_label), ("--expect-input", args.expect_input),
                        ("--expect-ref", args.expect_ref)]:
        for pair in pairs:
            replay.extend([flag, *pair])
    passes = re.findall(r"^Run number (\d+) of rule '([^']+)'", output, flags=re.M)
    report = {
        "status": status,
        "return_code": return_code,
        "failure": failure or ("Compiler or backend returned a nonzero exit" if return_code not in (0, None) else None)
        or ("Missing or invalid PDF or missing final log" if not pdf_hash or not final_log else None),
        "entry": entry.relative_to(root).as_posix(),
        "project_root": str(root),
        "scope": "partial" if args.partial else "full",
        "omitted_includes": omissions,
        "cwd": str(project),
        "command": command,
        "rebuild_arguments": replay,
        "engine_banner": final_log.splitlines()[0] if final_log else None,
        "latexmk_banner": next((l for l in output.splitlines() if "This is Latexmk," in l), None),
        "bibliography_banner": next((l for l in bibliography_log.splitlines()
                                     if "This is BibTeX" in l or "This is Biber" in l), None),
        "observed_font_files": sorted({l[6:] for l in recorder_text.splitlines() if l.startswith("INPUT ")
                                       and Path(l[6:]).suffix.lower() in {".pfb", ".otf", ".ttf", ".ttc"}}),
        "entry_class": declaration,
        "document_classes": classes,
        "packages": packages,
        "resolved_labels": labels,
        "manuscript_checks": checks,
        "passes": [{"rule": rule, "pass": int(number)} for number, rule in passes],
        "project_inputs": sorted(inputs),
        "external_inputs": external,
        "project_input_sha256": hashes,
        "pdf": pdf.name if pdf_hash else None,
        "pdf_sha256": pdf_hash,
        "final_log": log.name if log.is_file() else None,
        "build_output": "build-output.txt",
        "first_error_candidate": root_cause,
        "diagnostics": findings,
    }
    (build / "build-output.txt").write_text(output or (failure or ""), encoding="utf-8")
    (build / "verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{status}: {build / 'verification.json'}")
    return {"verified": 0, "failed": 1, "needs_review": 2}[status]


if __name__ == "__main__":
    raise SystemExit(main())
