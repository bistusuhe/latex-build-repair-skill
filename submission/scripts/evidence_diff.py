"""Report source-located candidate changes to scientific content in LaTeX."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import difflib
import json
from pathlib import Path
import re


COMMENT = re.compile(r"(?<!\\)(?:\\\\)*(%[^\n]*)")
# A Han character commonly touches the next number. Keep the usual identifier
# exclusions so that digits inside sample_A12, v2.1 or α3 are not quantities.
NUMBER_START = r"(?:(?<![\w\\.])|(?<=[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]))"
SCALAR = r"[-+−]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][-+−]?\d+)?(?!\d)"
NUMBER = NUMBER_START + SCALAR
CITE_ARG = r"(?:\[(?:[^\[\]]|\[[^\[\]]*\])*\]\s*)*\{[^{}]*\}"
BIB_ENTRY = re.compile(r"(?mi)(?:^|(?<=[})]))[ \t]*@(?!string\b|preamble\b|comment\b)([a-z]+)\s*([{(])\s*([^,\s{}()]+)\s*,")
PATTERNS = {
    "number": re.compile(NUMBER),
    "formula": re.compile(
        r"\\begin\{(?P<env>(?:equation|alignat|align|flalign|gather|multline|eqnarray)\*?)\}.*?\\end\{(?P=env)\}"
        r"|\\\[.*?\\\]|\\\(.*?\\\)|(?<!\\)\$\$.*?(?<!\\)\$\$|(?<![\\$])\$(?!\$).*?(?<!\\)\$",
        re.S,
    ),
    # Only multicite commands own subsequent groups. A single \cite{a} may be
    # followed by unrelated text in braces.
    "citation": re.compile(
        rf"\\[A-Za-z]*[Cc]ite(?:s|range)\*?\s*(?:\([^)]*\)\s*)*{CITE_ARG}(?:\s*{CITE_ARG})*"
        rf"|\\[A-Za-z]*[Cc]ite[A-Za-z]*\*?\s*{CITE_ARG}"),
    "bib_entry": BIB_ENTRY,
    "label_or_reference": re.compile(r"\\(?:label|(?:eq|page|auto|name|[cC])?ref)\*?\s*\{[^{}]*\}"),
    "template": re.compile(r"\\documentclass\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}"),
    "package": re.compile(r"\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\}"
                          r"|\\PassOptionsToPackage\s*\{[^{}]*\}\s*\{[^{}]*\}"),
}

SEPARATOR = r"(?:\s|~|\\[,;:!]|\\thinspace\b)"
SPACE = SEPARATOR + "*"
MATH_NUMBER = rf"[-+−]?(?:(?<![\\$])\$\s*{SCALAR}\s*\$(?!\$)|\\\(\s*{SCALAR}\s*\\\)|\\num\{{{SCALAR}\}})"
PREFIX = r"(?:da|[yzafpnuµμmcdhkMGTPEZY]|\\(?:mu|micro|textmu)\s*)?"
BASE = r"(?:mol|kat|rad|Pa|Hz|Gy|Sv|Wb|lm|lx|Bq|eV|Da|Ohm|[gmslLAKVNWJCFSTHΩ])"
SYMBOL = rf"(?:{PREFIX}{BASE}|min|hr|h|day|°[CF]|\\?%)(?![A-Za-z])"
EXPONENT = r"\^\s*(?:\{[-+−]?\d+\}|[-+−]?\d+)"
POWER = rf"(?:{EXPONENT}|\${EXPONENT}\$|\\\({EXPONENT}\\\)|[²³])"
UNIT = rf"{SYMBOL}(?:\s*{POWER})?"
# A space alone is ambiguous in prose. Require an exponent for a product
# written with just a space between unit symbols, as in mg kg$^{-1}$.
PLAIN_UNIT = rf"{UNIT}(?:{SPACE}(?:/|·|\\cdot|\bper\b){SPACE}{UNIT}|{SEPARATOR}+{SYMBOL}\s*{POWER})*"
QUANTITY = re.compile(
    rf"(?:{NUMBER}|{MATH_NUMBER}){SPACE}(?:\\(?:mathrm|text|si|unit)\s*\{{[^{{}}]+\}}|{PLAIN_UNIT})"
    r"|\\(?:SI|qty)\s*(?:\[[^\]]*\]\s*)?\{[^{}]+\}\s*\{[^{}]+\}")
TABLE = re.compile(r"\\begin\{(tabular\*?|tabularx|longtable)\}(.*?)\\end\{\1\}", re.S)
TABLE_RULE = re.compile(r"\\(?:toprule|midrule|bottomrule|hline)\b(?:\s*\[[^\]]*\])?"
                        r"|\\(?:cmidrule|cline)(?:\([^)]*\))?\s*\{[^{}]*\}")
QUALIFIER = re.compile(
    r"\b(?:no|not|without|never|non[- ]?significant|significant(?:ly)?|"
    r"increas(?:e[ds]?|ing)|decreas(?:e[ds]?|ing)|higher|lower|positive|negative|"
    r"associated|caus(?:e[ds]?|al))\b|"
    r"(?:[无有]|[未不](?:达到|达|具有|具备|具|见|呈现|显示)?)?(?:统计学(?:意义|差异|显著性?)|显著性?)|"
    r"未见|未能|[未不](?=升高|降低|增加|减少|支持|相关)|升高|降低|增加|减少|正相关|负相关|因果",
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


def line_recorder(text):
    newlines = [m.start() for m in re.finditer("\n", text)]

    def record(pos, raw):
        return {"line": bisect_right(newlines, pos) + 1, "text": " ".join(raw.split())}

    return record


def bib_fields(text):
    record = line_recorder(text)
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


def table_rows(text):
    record = line_recorder(text)
    for table in TABLE.finditer(text):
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
        yield rows


def table_fields(tables):
    for index, rows in enumerate(tables, 1):
        if not rows:
            continue
        headers = [item["text"] for item in rows[0]]
        for row in rows[1:]:
            for col, cell in enumerate(row[1:], 1):
                column = headers[col] if col < len(headers) else f"#{col + 1}"
                yield (index, row[0]["text"], column), dict(cell, row_line=row[0]["line"],
                    column_line=rows[0][col]["line"] if col < len(headers) else None)


def keyed_changes(before, after, names):
    def collect(items):
        groups = defaultdict(list)
        for key, item in items:
            groups[key].append(item)
        return groups

    left, right = collect(before), collect(after)
    return [{**dict(zip(names, key)), "before": left[key], "after": right[key]}
            for key in sorted(left.keys() | right.keys())
            if [v["text"] for v in left[key]] != [v["text"] for v in right[key]]]


def table_changes(before, after):
    left, right = list(table_rows(before)), list(table_rows(after))
    for old, new in zip(left, right):
        if not old or not new:
            continue
        # Keep the original row key when a whole column, including the one
        # identifying rows, moved. Compare the cells even after realigning.
        headings = [item["text"] for item in old[0]]
        revised = [item["text"] for item in new[0]]
        if (headings[0] != revised[0] and headings.count(headings[0]) == 1
                and sorted(headings) == sorted(revised) and all(len(r) == len(revised) for r in new)):
            col = revised.index(headings[0])
            for row in new:
                row.insert(0, row.pop(col))

    def row_headings(tables):
        for index, rows in enumerate(tables, 1):
            if rows:
                yield (index,), rows[0][0]

    return {
        "table_header": keyed_changes(row_headings(left), row_headings(right), ("table",)),
        "table_cell": keyed_changes(table_fields(left), table_fields(right), ("table", "row", "column")),
    }


def mask_comments(text):
    # Preserve original offsets and line numbering after masking comments.
    return COMMENT.sub(lambda match: match[0][:-len(match[1])] + " " * len(match[1]), text)


def features(text):
    record = line_recorder(text)
    return {
        kind: [record(match.start(), match[0]) for match in pattern.finditer(text)]
        for kind, pattern in {**PATTERNS, "quantity": QUANTITY}.items()
    }


def claim_contexts(text):
    """Keep the surrounding statement when a number or cite key survives an edit."""
    record = line_recorder(text)
    # Tables have their own row/column alignment. Preserve offsets and separate
    # adjacent prose even when a table is moved intact.
    text = TABLE.sub(lambda m: "\n" * len(m[0]), text)
    start = 0
    for boundary in re.finditer(r"[。！？；!?;]|[.](?=\s|$)|\n[ \t]*\n+|\\(?:begin|end)\{document\}|\Z", text):
        end = boundary.start() if boundary[0].startswith(("\n", "\\")) else boundary.end()
        raw = text[start:end]
        pos = start + len(raw) - len(raw.lstrip())
        start = boundary.end()
        sentence = " ".join(raw.split())
        if not sentence:
            continue
        # A braced expression following an isolated citation is a separate group.
        cite = PATTERNS["citation"].match(sentence)
        if cite and re.fullmatch(r"\s*\{[^{}]*\}", sentence[cite.end():]):
            continue
        anchors = tuple(tuple(m[0] for m in pattern.finditer(sentence))
                        for pattern in (PATTERNS["number"], QUANTITY, PATTERNS["citation"]))
        if any(anchors):
            yield anchors, record(pos, sentence)


def context_changes(before, after):
    left, right = list(claim_contexts(before)), list(claim_contexts(after))
    pairs = difflib.SequenceMatcher(None, [key for key, _ in left], [key for key, _ in right], autojunk=False)
    for i, j, count in pairs.get_matching_blocks():
        for (_, old), (_, new) in zip(left[i:i + count], right[j:j + count]):
            if old["text"] != new["text"]:
                yield {"operation": "replace", "before": [old], "after": [new]}


def claim_changes(before, after):
    left, right = before.splitlines(), after.splitlines()
    changes = []
    for tag, i, j, k, l in difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        old, new = " ".join(left[i:j]).lower(), " ".join(right[k:l]).lower()
        terms = QUALIFIER.findall(old)
        if terms == QUALIFIER.findall(new):
            # "A increased; B decreased" can become "B increased; A decreased"
            # without changing the direction words. Flag strict permutations
            # around contrasting terms, not arbitrary prose revisions.
            if len(set(terms)) < 2:
                continue
            words = r"[\u3400-\u9fff]|[a-z0-9_]+"
            first, second = re.findall(words, old), re.findall(words, new)
            if first == second or sorted(first) != sorted(second):
                continue
        changes.append({"operation": tag, "before": [{"line": n + 1, "text": left[n].strip()} for n in range(i, j)],
                        "after": [{"line": n + 1, "text": right[n].strip()} for n in range(k, l)]})
    return changes


def compare(before, after, before_path, after_path):
    # Percentages in plain-language source records do not begin TeX comments.
    def visible(text, path):
        return text if Path(path).suffix.lower() in {".txt", ".md"} else mask_comments(text)

    old_text, new_text = visible(before, before_path), visible(after, after_path)
    left, right = features(old_text), features(new_text)
    candidates = {}
    for kind, old in left.items():
        new = right[kind]
        pairs = difflib.SequenceMatcher(None, [item["text"] for item in old], [item["text"] for item in new], autojunk=False)
        candidates[kind] = [
            {"operation": tag, "before": old[i:j], "after": new[k:l]}
            for tag, i, j, k, l in pairs.get_opcodes() if tag != "equal"
        ]
    candidates.update(table_changes(old_text, new_text))
    candidates["bib_field"] = keyed_changes(bib_fields(before), bib_fields(after), ("key", "field"))
    if any(Path(p).suffix.lower() in {".tex", ".ltx", ".txt", ".md"} for p in (before_path, after_path)):
        candidates["claim_qualifier"] = claim_changes(old_text, new_text)
        candidates["claim_context"] = list(context_changes(old_text, new_text))
    return {
        "before": before_path, "after": after_path,
        "candidates": {kind: entries for kind, entries in candidates.items() if entries},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--also", nargs=2, type=Path, action="append", default=[], metavar=("BEFORE", "AFTER"),
                        help="Add a file pair to a combined report and patch")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--patch", type=Path, help="Also write a unified line diff")
    args = parser.parse_args()
    pairs = [(args.before, args.after), *args.also]
    sources = {path.resolve() for pair in pairs for path in pair}
    destinations = [path.resolve() for path in (args.report, args.patch) if path is not None]
    if sources.intersection(destinations) or len(set(destinations)) != len(destinations):
        parser.error("report and patch must be distinct from each other and both inputs")
    try:
        reports, patch = [], []
        for old, new in pairs:
            before, after = (path.read_text(encoding="utf-8-sig") for path in (old, new))
            item = compare(before, after, old.as_posix(), new.as_posix())
            reports.append(item)
            if args.patch:
                patch.extend(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                                  item["before"], item["after"], lineterm=""))
        report = {"files": reports} if args.also else reports[0]
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.patch:
            args.patch.write_text("".join(line + "\n" for line in patch), encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    count = sum(len(group) for item in reports for group in item["candidates"].values())
    print(f"{count} candidate change groups: {args.report}")


if __name__ == "__main__":
    main()
