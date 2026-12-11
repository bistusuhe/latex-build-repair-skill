"""Report source-located candidate changes to scientific content in LaTeX."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import difflib
import json
from pathlib import Path
import re


COMMENT = re.compile(r"(?<!\\)(?:\\\\)*(%[^\n]*)")
PATTERNS = {
    "number": re.compile(r"(?<![\w\\.])[-+−]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][+-]?\d+)?(?!\d)"),
    "formula": re.compile(
        r"\\begin\{(?P<env>(?:equation|alignat|align|flalign|gather|multline|eqnarray)\*?)\}.*?\\end\{(?P=env)\}"
        r"|\\\[.*?\\\]|\\\(.*?\\\)|(?<!\\)\$\$.*?(?<!\\)\$\$|(?<![\\$])\$(?!\$).*?(?<!\\)\$",
        re.S,
    ),
    "citation": re.compile(r"\\(?:[A-Za-z]*[Cc]ite[A-Za-z]*|nocite)\*?\s*(?:\[[^\]]*\]\s*)*\{[^{}]*\}"),
    "bib_entry": re.compile(r"(?mi)^\s*@(?!string\b|preamble\b|comment\b)[a-z]+\s*[{(]\s*[^,\s{}()]+\s*,"),
    "label_or_reference": re.compile(r"\\(?:label|(?:eq|page|auto|name|[cC])?ref)\*?\s*\{[^{}]*\}"),
    "template": re.compile(r"\\documentclass\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}"),
    "package": re.compile(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}"
                          r"|\\PassOptionsToPackage\s*\{[^{}]*\}\s*\{[^{}]*\}"),
}

NUMBER = PATTERNS["number"].pattern
SPACE = r"(?:\s|~|\\[,;:!]|\\thinspace\b)*"
PREFIX = r"(?:da|[yzafpnuµμmcdhkMGTPEZY]|\\(?:mu|micro|textmu)\s*)?"
BASE = r"(?:mol|kat|rad|Pa|Hz|Gy|Sv|Wb|lm|lx|Bq|eV|Da|Ohm|[gmslLAKVNWJCFSTHΩ])"
UNIT = rf"(?:{PREFIX}{BASE}|min|hr|h|day|°[CF]|\\?%)(?![A-Za-z])(?:\s*\^\s*(?:\{{[-+]?\d+\}}|[-+]?\d+)|[²³])?"
PLAIN_UNIT = rf"{UNIT}(?:{SPACE}(?:/|·|\\cdot){SPACE}{UNIT})*"
QUANTITY = re.compile(
    rf"{NUMBER}{SPACE}(?:\\(?:mathrm|text|si|unit)\s*\{{[^{{}}]+\}}|{PLAIN_UNIT})"
    r"|\\(?:SI|qty)\s*(?:\[[^\]]*\]\s*)?\{[^{}]+\}\s*\{[^{}]+\}")
TABLE = re.compile(r"\\begin\{(tabular\*?|tabularx|longtable)\}(.*?)\\end\{\1\}", re.S)
TABLE_RULE = re.compile(r"\\(?:toprule|midrule|bottomrule|hline)\b(?:\s*\[[^\]]*\])?"
                        r"|\\(?:cmidrule|cline)(?:\([^)]*\))?\s*\{[^{}]*\}")
BIB_ENTRY = re.compile(r"(?mi)^[ \t]*@(?!string\b|preamble\b|comment\b)([a-z]+)\s*([{(])\s*([^,\s{}()]+)\s*,")
QUALIFIER = re.compile(
    r"\b(?:no|not|without|never|non[- ]?significant|significant(?:ly)?|"
    r"increas(?:e[ds]?|ing)|decreas(?:e[ds]?|ing)|higher|lower|positive|negative|"
    r"associated|caus(?:e[ds]?|al))\b|未见|未能|不显著|无显著|[未不](?=显著|升高|降低|增加|减少|支持)|"
    r"显著|升高|降低|增加|减少|正相关|负相关|因果",
    re.I)


def skip_group(text, start, opening="{", closing="}"):
    depth = 1
    pos = start + 1
    while pos < len(text) and depth:
        ch = text[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == closing:
            depth -= 1
        elif ch == opening:
            depth += 1
        pos += 1
    return pos


def bib_fields(text, record):
    for entry in BIB_ENTRY.finditer(text):
        pos = entry.end()
        while pos < len(text):
            field = re.match(r"[\s,]*([a-zA-Z][\w:-]*)\s*=\s*", text[pos:])
            if not field:
                break
            start = pos + field.start(1)
            pos += field.end()
            value_start = pos
            while pos < len(text) and text[pos] not in ",})":
                if text[pos] == "{":
                    pos = skip_group(text, pos)
                elif text[pos] == '"':
                    pos += 1
                    while pos < len(text) and text[pos] != '"':
                        if text[pos] == "{":
                            pos = skip_group(text, pos)
                        else:
                            pos += 2 if text[pos] == "\\" else 1
                    pos += 1
                else:
                    pos += 1
            yield (entry[3], field[1].lower()), record(start, text[value_start:pos])


def table_fields(text, record):
    for index, table in enumerate(TABLE.finditer(text), 1):
        body = table[2]
        pos = 0
        # Consume width, optional position and the balanced column specification.
        for _ in range(2 if table[1] in {"tabularx", "tabular*"} else 1):
            opt = re.match(r"\s*(?:\[[^\]]*\]\s*)?", body[pos:])
            pos += opt.end()
            if body[pos:pos + 1] == "{":
                pos = skip_group(body, pos)
        body = TABLE_RULE.sub(lambda m: " " * len(m[0]), body)
        rows, row = [], []
        start = pos
        group_end = pos
        for boundary in re.finditer(r"\\\\(?:\*|\[[^\]]*\])?|\\tabularnewline\b|\\.|[{}&]|\Z", body[pos:]):
            end = pos + boundary.start()
            token = boundary[0]
            if end < group_end:
                continue
            if token == "{":
                group_end = skip_group(body, end)
                continue
            if token not in {"&", ""} and not token.startswith((r"\\", r"\tabularnewline")):
                continue
            raw = body[start:end]
            cell_start = table.start(2) + start + len(raw) - len(raw.lstrip())
            row.append(record(cell_start, raw))
            start = pos + boundary.end()
            if token != "&":
                if any(cell["text"] for cell in row):
                    rows.append(row)
                row = []
        if not rows:
            continue
        headers = [item["text"] for item in rows[0]]
        for row in rows[1:]:
            for col, cell in enumerate(row[1:], 1):
                column = headers[col] if col < len(headers) else f"#{col + 1}"
                yield (index, row[0]["text"], column), dict(cell, row_line=row[0]["line"],
                    column_line=rows[0][col]["line"] if col < len(headers) else None)


def keyed_changes(before, after, extract, names):
    def collect(text):
        newlines = [m.start() for m in re.finditer("\n", text)]
        def record(pos, raw):
            return {"line": bisect_right(newlines, pos) + 1, "text": " ".join(raw.split())}
        groups = defaultdict(list)
        for key, item in extract(text, record):
            groups[key].append(item)
        return groups

    left, right = collect(before), collect(after)
    return [{**dict(zip(names, key)), "before": left[key], "after": right[key]}
            for key in sorted(left.keys() | right.keys())
            if [v["text"] for v in left[key]] != [v["text"] for v in right[key]]]


def mask_comments(text):
    # Preserve original offsets and line numbering after masking comments.
    return COMMENT.sub(lambda match: match[0][:-len(match[1])] + " " * len(match[1]), text)


def features(text):
    masked = mask_comments(text)
    newlines = [match.start() for match in re.finditer("\n", text)]
    return {
        kind: [{"line": bisect_right(newlines, match.start()) + 1,
                "text": " ".join(match[0].split())} for match in pattern.finditer(masked)]
        for kind, pattern in {**PATTERNS, "quantity": QUANTITY}.items()
    }


def claim_changes(before, after):
    left, right = (mask_comments(s).splitlines() for s in (before, after))
    changes = []
    for tag, i, j, k, l in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        old, new = " ".join(left[i:j]), " ".join(right[k:l])
        if QUALIFIER.findall(old.lower()) == QUALIFIER.findall(new.lower()):
            continue
        changes.append({"operation": tag, "before": [{"line": n + 1, "text": left[n].strip()} for n in range(i, j)],
                        "after": [{"line": n + 1, "text": right[n].strip()} for n in range(k, l)]})
    return changes


def compare(before, after, before_path, after_path):
    left, right = features(before), features(after)
    candidates = {}
    for kind, old in left.items():
        new = right[kind]
        pairs = difflib.SequenceMatcher(None, [item["text"] for item in old], [item["text"] for item in new], autojunk=False)
        candidates[kind] = [
            {"operation": tag, "before": old[i:j], "after": new[k:l]}
            for tag, i, j, k, l in pairs.get_opcodes() if tag != "equal"
        ]
    candidates["table_cell"] = keyed_changes(mask_comments(before), mask_comments(after), table_fields,
                                              ("table", "row", "column"))
    candidates["bib_field"] = keyed_changes(before, after, bib_fields, ("key", "field"))
    if any(Path(p).suffix.lower() in {".tex", ".ltx", ".txt", ".md"} for p in (before_path, after_path)):
        candidates["claim_qualifier"] = claim_changes(before, after)
    return {
        "before": before_path, "after": after_path,
        "candidates": {kind: entries for kind, entries in candidates.items() if entries},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--patch", type=Path, help="Also write a unified line diff")
    args = parser.parse_args()
    sources = {args.before.resolve(), args.after.resolve()}
    destinations = [path.resolve() for path in (args.report, args.patch) if path is not None]
    if sources.intersection(destinations) or len(set(destinations)) != len(destinations):
        parser.error("report and patch must be distinct from each other and both inputs")
    try:
        before, after = (path.read_text(encoding="utf-8-sig") for path in (args.before, args.after))
        report = compare(before, after, args.before.as_posix(), args.after.as_posix())
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.patch:
            delta = difflib.unified_diff(before.splitlines(), after.splitlines(), report["before"], report["after"], lineterm="")
            args.patch.write_text("".join(line + "\n" for line in delta), encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    print(f"{sum(map(len, report['candidates'].values()))} candidate change groups: {args.report}")


if __name__ == "__main__":
    main()
