"""Check a case result against its declared shape and referenced artifacts."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re


TYPES = {
    "object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,),
    "integer": (int,), "number": (int, float), "null": (type(None),),
}
SCHEMA_FIELDS = {"type", "properties", "required", "items", "enum", "const", "additionalProperties"}
ANNOTATIONS = {"$schema", "$id", "title", "description", "examples", "default", "$comment"}
ARTIFACT_GROUPS = {"artifacts", "deliverables", "outputs", "required_files", "required_artifacts", "output_files", "files"}
PATH_FIELDS = {"artifact", "artifact_path", "main_tex", "entry_tex", "source_tex", "tex_path",
               "output_path", "pdf_path", "source_path", "main_file", "editable_source", "path", "file"}
ENTRY_FIELDS = {"main_tex", "entry_tex", "main_file"}
ANNOTATIONS.add("x-artifact")


def strict_json(path):
    def pairs(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise ValueError(f"Duplicate JSON key: {key}")
            obj[key] = value
        return obj

    def reject_constant(value):
        raise ValueError(f"Non-JSON constant: {value}")

    def finite_float(value):
        converted = float(value)
        if not math.isfinite(converted):
            raise ValueError(f"JSON number outside supported finite range: {value}")
        return converted

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=reject_constant, parse_float=finite_float)


def nested_path(pointer, key):
    return pointer + "/" + str(key).replace("~", "~0").replace("/", "~1")


def json_equal(left, right):
    if type(left) in TYPES["number"] and type(right) in TYPES["number"]:
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(json_equal(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(json_equal(a, b) for a, b in zip(left, right))
    return left == right


def validate_shape(value, schema, pointer, errors, manual):
    if isinstance(schema, bool):
        if not schema:
            errors.append(f"{pointer or '/'}: prohibited by schema")
        return
    if not isinstance(schema, dict):
        manual.append(f"{pointer or '/'}: review non-object schema")
        return
    label = pointer or "/"
    unsupported = schema.keys() - SCHEMA_FIELDS - ANNOTATIONS
    if unsupported:
        manual.append(f"{label}: check {', '.join(sorted(unsupported))}")
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if not isinstance(types, list) or any(not isinstance(kind, str) or kind not in TYPES for kind in types):
        manual.append(f"{label}: review type declaration")
    elif types and not any(type(value) in TYPES[kind] or (
        kind == "integer" and type(value) is float and value.is_integer()
    ) for kind in types):
        errors.append(f"{label}: expected {' or '.join(types)}")
        return
    if "enum" in schema and isinstance(schema["enum"], list) and not any(json_equal(value, item) for item in schema["enum"]):
        errors.append(f"{label}: value outside the declared enum")
    if "const" in schema and not json_equal(value, schema["const"]):
        errors.append(f"{label}: value differs from the declared constant")
    if isinstance(value, dict):
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        if isinstance(required, list) and all(isinstance(key, str) for key in required):
            errors.extend(f"{nested_path(pointer, key)}: missing required field" for key in required if key not in value)
        else:
            manual.append(f"{label}: review required fields")
        if not isinstance(properties, dict):
            manual.append(f"{label}: review field declarations")
            return
        for key, child in value.items():
            if key in properties:
                validate_shape(child, properties[key], nested_path(pointer, key), errors, manual)
            elif "additionalProperties" in schema:
                validate_shape(child, schema["additionalProperties"], nested_path(pointer, key), errors, manual)
    if isinstance(value, list) and "items" in schema:
        for index, child in enumerate(value):
            validate_shape(child, schema["items"], nested_path(pointer, index), errors, manual)


def select(value, pointer):
    if not pointer.startswith("/"):
        raise ValueError("expected a JSON pointer starting with /")
    for part in pointer[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", key) and int(key) < len(value):
            value = value[int(key)]
        else:
            raise ValueError("missing from result")
    return value


def permits_null(schema):
    """Only drop a conventional path when the contract explicitly allows null."""
    if not isinstance(schema, dict):
        return False
    types, choices = schema.get("type"), schema.get("enum")
    return (types == "null" or (isinstance(types, list) and "null" in types)
            or (isinstance(choices, list) and None in choices)
            or ("const" in schema and schema["const"] is None))


def artifact_fields(value, schema, pointer="", group=False):
    """Discover delivered paths from declared properties, never from arbitrary result prose."""
    if not isinstance(schema, dict) or (value is None and permits_null(schema)):
        return
    if schema.get("x-artifact") is True:
        yield pointer
        return
    if isinstance(value, dict):
        # A prose/custom field map or a required-only schema can also declare paths.
        properties = schema.get("properties", {} if schema.keys() & SCHEMA_FIELDS else schema)
        if not isinstance(properties, dict):
            return
        required = schema.get("required", [])
        required = required if isinstance(required, list) else []
        extra = schema.get("additionalProperties")
        for key, child in value.items():
            known_output = not pointer and key in (ARTIFACT_GROUPS | PATH_FIELDS)
            if (key not in properties and key not in required and not group and not known_output
                    and not isinstance(extra, dict)):
                continue
            path = nested_path(pointer, key)
            child_schema = properties.get(key, extra)
            if key in PATH_FIELDS and (group or key not in {"path", "file", "source_path"} or not pointer):
                if not isinstance(child, (dict, list)):
                    if child is not None or not permits_null(child_schema):
                        yield path
                    continue
            yield from artifact_fields(child, child_schema if isinstance(child_schema, dict) else {},
                                       path, key in ARTIFACT_GROUPS or key == "artifact")
    elif isinstance(value, list):
        for i, child in enumerate(value):
            path = nested_path(pointer, i)
            if group and isinstance(child, str):
                yield path
            else:
                yield from artifact_fields(child, schema.get("items", {}), path, group)
    elif group and isinstance(value, str) and pointer.rsplit("/", 1)[-1] in ARTIFACT_GROUPS:
        yield pointer


def contract_files(contract, manual):
    if not isinstance(contract, dict):
        return
    for key in sorted((ARTIFACT_GROUPS | PATH_FIELDS) & contract.keys()):
        items = contract[key]
        for item in items if isinstance(items, list) else [items]:
            path = item.get("path") if isinstance(item, dict) else item
            if isinstance(path, str) and re.fullmatch(r"[^\r\n<>*?{}]+\.[\w-]+", path):
                yield f"output_contract.{key}", path
            else:
                manual.append(f"Enumerate the requested files in output_contract.{key} using --file")


TEX_LITERAL = re.compile(
    r"\\begin\s*\{(?P<env>verbatim\*?|Verbatim\*?|lstlisting|minted)\}[\s\S]*?\\end\s*\{(?P=env)\}"
    r"|\\verb(?![a-zA-Z])\*?(?P<sep>\S)[^\n]*?(?P=sep)"
    r"|\\[\\%]|%[^\n]*")
DEPENDENCY = re.compile(
    r"\\(?P<cmd>input|include|subfile|bibliography|addbibresource|includegraphics)\*?(?![a-zA-Z])"
    r"\s*(?:\[[^\]]*\]\s*)?(?:\{(?P<arg>[^{}]*)\}|(?P<bare>[^\s{}%]+))")
SUFFIXES = {"input": (".tex",), "include": (".tex",), "subfile": (".tex",),
            "bibliography": (".bib",), "addbibresource": (".bib",),
            "includegraphics": (".pdf", ".png", ".jpg", ".jpeg", ".eps", ".mps")}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_files(root, declarations, reports, errors, manual, inventory, preserve=()):
    visited = set()
    recorded = {}
    launch_dirs = {}
    built_pdfs = {}
    preserved = set()

    def check(path, origin):
        try:
            if not isinstance(path, str) or not path.strip():
                raise ValueError("artifact path must be a nonempty string")
            target = (root / path).resolve()
            if not target.is_relative_to(root) or not target.is_file() or not target.stat().st_size:
                raise ValueError("expected a nonempty file inside the output directory")
        except (OSError, ValueError, RuntimeError) as exc:
            errors.append(f"{origin}: {path!r}: {exc}")
            return None
        label = target.relative_to(root).as_posix()
        if label not in inventory:
            inventory.append(label)
        return target

    for path, digest in preserve:
        if Path(path).anchor or ".." in Path(path).parts or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
            errors.append("--preserve requires an output-relative path and an original SHA-256")
            continue
        target = check(path, "--preserve")
        if target:
            if sha256(target) != digest.lower():
                errors.append(f"{path}: preserved file differs from its original SHA-256")
            else:
                preserved.add(target)

    for report_path in reports:
        report = strict_json(report_path)
        if not isinstance(report, dict) or report.get("status") != "verified":
            errors.append(f"{report_path}: expected a verified clean build of the delivered tree")
            continue
        if not all(isinstance(report.get(k), str) for k in ("cwd", "entry")) or not isinstance(report.get("project_inputs"), list):
            errors.append(f"{report_path}: incomplete build report")
            continue
        cwd = Path(report["cwd"]).resolve()
        project_root = report.get("project_root", report["cwd"])
        if not isinstance(project_root, str):
            errors.append(f"{report_path}: invalid project root")
            continue
        project = Path(project_root).resolve()
        if not project.is_relative_to(root) or not cwd.is_relative_to(project) or not cwd.is_dir():
            errors.append(f"{report_path}: rebuild from the delivered tree inside {root}")
            continue
        if report.get("scope") == "partial":
            manual.append(f"{report_path}: partial build. Confirm that the requested scope permits all omitted chapters")
        names = [report["entry"], *report["project_inputs"]]
        if any(not isinstance(n, str) or not n or Path(n).anchor or ".." in Path(n).parts for n in names):
            errors.append(f"{report_path}: expected project-relative input paths")
            continue
        hashes = report.get("project_input_sha256")
        if not isinstance(hashes, dict) or hashes.keys() != set(names):
            errors.append(f"{report_path}: rebuild to obtain SHA-256 for the entry and every recorded input")
            continue
        for name in sorted(hashes):
            expected = hashes[name]
            if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
                errors.append(f"{report_path}: invalid SHA-256 for {name}. Rebuild the project")
                continue
            target = check(str(project / name), str(report_path))
            if target:
                if not target.is_relative_to(project) or (name == report["entry"] and not target.is_relative_to(cwd)):
                    errors.append(f"{name}: outside the reported project or entry working directory")
                    continue
                if sha256(target) != expected:
                    errors.append(f"{name}: content differs from {report_path}. Rebuild from the delivered files")
                    continue
                launch_dirs.setdefault(target, set()).add(cwd)
                recorded.setdefault(cwd, set()).add(target)
                if name == report["entry"]:
                    digests = built_pdfs.setdefault(target, set())
                    digest = report.get("pdf_sha256")
                    if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
                        digests.add(digest)

    def scan(source, cwd):
        if (source, cwd) in visited:
            return
        visited.add((source, cwd))
        data = TEX_LITERAL.sub(lambda m: " " + "\n" * m[0].count("\n"),
                               source.read_text(encoding="utf-8-sig", errors="replace"))
        graphics_dirs = [cwd / folder for spec in re.finditer(r"\\graphicspath\s*\{((?:\s*\{[^{}]*\}\s*)+)\}", data)
                         for folder in re.findall(r"\{([^{}]*)\}", spec[1])]
        for match in DEPENDENCY.finditer(data):
            cmd = match["cmd"]
            raw = match["arg"] if match["arg"] is not None else match["bare"]
            origin = f"{source.relative_to(root).as_posix()}:{data.count(chr(10), 0, match.start()) + 1}"
            for name in raw.split(",") if cmd == "bibliography" else [raw]:
                name = name.strip()
                if not name or any(token in name for token in ("\\", "#", "$", "{", "}")):
                    manual.append(f"{origin}: verify computed dependency {name!r} against the clean build")
                    continue
                names = [name] if Path(name).suffix else [name, *(name + ext for ext in SUFFIXES[cmd])]
                dirs = [cwd, *graphics_dirs] if cmd == "includegraphics" else [cwd]
                options = [folder / filename for folder in dirs for filename in names]
                target = next((p for p in options if p.is_file()), None)
                if target is None and cwd in recorded:
                    # TeX can resolve literal names through project search paths.
                    target = next((p for p in sorted(recorded[cwd]) if any(
                        p.as_posix().endswith("/" + n) for n in names)), None)
                target = check(str(target or options[0]), origin)
                if target and target.suffix.lower() in {".tex", ".ltx"}:
                    scan(target, cwd)

    # A fragment may be built by a wrapper. Only the entry itself can satisfy a main-file field.
    for entry in built_pdfs:
        for cwd in launch_dirs[entry]:
            scan(entry, cwd)
    main_files, declared_entries, pdfs, other_pdfs = {}, {}, [], {}
    for origin, name in declarations:
        target = check(name, origin)
        if not target:
            continue
        scope, _, field = origin.removeprefix("output_contract.").rpartition("/")
        is_tex = target.suffix.lower() in {".tex", ".ltx"}
        if reports and field in ENTRY_FIELDS and (is_tex or field != "main_file"):
            main_files.setdefault(scope, set()).add(target)
            if target not in built_pdfs:
                errors.append(f"{origin}: no supplied build report has {name} as its entry")
        if is_tex:
            # A pinned, uncompiled example can be delivered as-is. Never relax
            # checks for a main field or an input observed in a real build.
            if target in preserved and target not in launch_dirs and field not in ENTRY_FIELDS:
                continue
            if reports and target not in launch_dirs and field not in ENTRY_FIELDS:
                errors.append(f"{origin}: {name} is neither an entry nor a recorded input of a supplied build. "
                              "For an explicitly unchanged attachment use --preserve PATH ORIGINAL_SHA256")
            if target in built_pdfs:
                declared_entries.setdefault(scope, set()).add(target)
            for cwd in launch_dirs.get(target, {target.parent}):
                scan(target, cwd)
        if field == "pdf_path" or target.suffix.lower() == ".pdf":
            with target.open("rb") as stream:
                if stream.read(5) != b"%PDF-":
                    errors.append(f"{origin}: {name} lacks a PDF header")
                    continue
            if reports and field == "pdf_path":
                pdfs.append((scope, origin, target))
            elif reports and target not in launch_dirs:
                other_pdfs[target] = origin

    # Bind a named manuscript PDF to the matching entry, even if the copy was renamed.
    # For generic paths, only match same-named outputs, never a recorded input figure.
    explicit = {target for _, _, target in pdfs}
    for target, origin in other_pdfs.items():
        if target not in explicit and any(p.with_suffix(".pdf").name == target.name for p in built_pdfs):
            pdfs.append((None, origin, target))
    for scope, origin, target in pdfs:
        if scope is None:
            entries = {p for p in built_pdfs if p.with_suffix(".pdf").name == target.name}
        else:
            entries = (main_files.get(scope) or declared_entries.get(scope) or main_files.get("")
                       or declared_entries.get("") or set(built_pdfs))
        if len(entries) > 1:
            entries = ({p for p in entries if p.with_suffix(".pdf") == target}
                       or {p for p in entries if p.stem == target.stem} or entries)
        digest = sha256(target)
        if not any(digest in built_pdfs.get(entry, set()) for entry in entries):
            errors.append(f"{origin}: PDF differs from the reported pdf_sha256 or the digest is missing. "
                          "Copy the PDF from the corresponding verified build")
        elif len(entries) > 1:
            manual.append(f"{origin}: identify the corresponding main_tex alongside this PDF")


def validate(case, result, output_root, required, artifacts, files=(), reports=(), inventory=None, preserve=()):
    errors, manual = [], []
    if not isinstance(case, dict) or not isinstance(result, dict):
        return ["The case and result must both be JSON objects"], manual
    if "case_id" not in case or case["case_id"] is None:
        errors.append("Input lacks case_id")
    elif "case_id" not in result or type(result["case_id"]) is not type(case["case_id"]) or result["case_id"] != case["case_id"]:
        errors.append("/case_id: differs from input")
    contract = case.get("output_contract")
    schema = contract.get("schema", contract) if isinstance(contract, dict) else contract
    if isinstance(schema, dict) and schema.keys() & SCHEMA_FIELDS:
        validate_shape(result, schema, "", errors, manual)
        if schema is not contract and set(contract) - {"schema"} - ARTIFACT_GROUPS:
            manual.append("Review contract requirements outside the schema member")
    else:
        manual.append("Read the original output_contract and check its fields, types, and wording directly")
    declarations = list(contract_files(contract, manual))
    declarations.extend(("--file", path) for path in files)
    # Prose may name no schema at all. Still validate conventional returned file fields.
    path_schema = schema if isinstance(schema, dict) else {"required": list(PATH_FIELDS | ARTIFACT_GROUPS)}
    pointers = set(artifacts) | set(artifact_fields(result, path_schema))
    for pointer in sorted(set(required) | pointers):
        try:
            value = select(result, pointer)
            if pointer in pointers:
                declarations.append((pointer, value))
        except (OSError, ValueError) as exc:
            errors.append(f"{pointer}: {exc}")
    inspect_files(output_root, declarations, reports, errors, manual, inventory if inventory is not None else [], preserve)
    return errors, sorted(set(manual))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--output-root", type=Path, help="Artifact root (default: directory containing result.json)")
    parser.add_argument("--require", action="append", default=[], metavar="POINTER", help="Check an additional required field")
    parser.add_argument("--artifact", action="append", default=[], metavar="POINTER", help="Check a field that names a delivered file")
    parser.add_argument("--file", action="append", default=[], metavar="PATH", help="Expected output path, e.g. from a prose contract")
    parser.add_argument("--preserve", action="append", nargs=2, default=[], metavar=("PATH", "ORIGINAL_SHA256"),
                        help="Verify an unchanged, source-only attachment by its supplied original digest")
    parser.add_argument("--build-report", action="append", default=[], type=Path, help="Clean verification.json built from the delivered tree")
    args = parser.parse_args()
    inventory = []
    try:
        case, result = strict_json(args.case), strict_json(args.result)
        errors, manual = validate(case, result, (args.output_root or args.result.parent).resolve(),
                                  args.require, args.artifact, args.file, args.build_report, inventory, args.preserve)
    except (OSError, ValueError) as exc:
        errors, manual = [str(exc)], []
    status = "invalid" if errors else "manual_checks_needed" if manual else "structural_checks_passed"
    print(json.dumps({"status": status, "errors": errors, "manual_checks": manual,
                      "checked_files": sorted(inventory)}, ensure_ascii=True, indent=2))
    return 1 if errors else 2 if manual else 0


if __name__ == "__main__":
    raise SystemExit(main())
